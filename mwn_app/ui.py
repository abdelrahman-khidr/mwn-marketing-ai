"""Tkinter desktop interface. Long-running work is isolated in a child process."""

import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from . import jobs, spending
from .chatgpt import ChatGPTError
from .config import (
    APP_DIR,
    APP_NAME,
    LANGUAGES,
    LONG_CLIP_SECONDS,
    OUT_DIR,
    PROJECT_DIR,
    PROJECTS_DIR,
    TASKS,
    YT_RE,
)
from .settings import (
    current_theme,
    random_caption_styles_enabled,
    save_settings,
)
from .setup_page import SetupPage
from .themes import LABELS as THEME_LABELS
from .themes import palette
from .transcription import (
    AUDIO_SOURCE,
    ensure_local_ollama,
    model_ready,
    project_source_kind,
    transcribe_clip_window,
)
from .utilities import (
    DELETED_MARKER,
    POST_COPY_FIELDS,
    _rebase_project_path,
    clean_post_text,
    clip_transcript_text,
    delete_project_folder,
    filter_projects,
    kill_process_tree,
    post_error_message,
    post_text_preview,
    project_summary,
    project_transcript_files,
    reveal_in_explorer,
    safe_name,
    save_clip_post_text,
    sweep_deleted_projects,
    update_saved_clip,
    write_json_atomic,
)

# Clip cards show this much of the post caption (the full text is one hover
# or "Edit post text" away). Was 220 while the card also showed the clip title.
CARD_POST_CAPTION_CHARS = 700
# Fixed height of the Community Post panel on every clip card (logical px).
CARD_POST_PANEL_HEIGHT = 300


# Shown on a clip card before any post text exists (2.9.6): post text is
# written only when the user asks for it.
EMPTY_POST_HINT = (
    "No post text yet. When you decide to post this clip, press Prepare post to make its "
    "cover and text together. To write your own text, press More, then Edit post text."
)


def card_post_preview(text):
    return post_text_preview(text, caption_limit=CARD_POST_CAPTION_CHARS)


def cover_export_path(clip_path):
    """Where "Save cover" puts a clip's cover: next to the clip, named after it."""
    clip = Path(clip_path)
    return clip.with_name(f"{clip.stem} - cover.png")


STUDIO_NAME = "Clip / Transcription Studio"
STUDIO_BREADCRUMB = "MWN  /  CLIP & TRANSCRIPTION STUDIO"


def _log_crash(context):
    """Append the current exception to runtime/crash.log (pythonw has no console)."""
    import traceback

    try:
        APP_DIR.mkdir(parents=True, exist_ok=True)
        with (APP_DIR / "crash.log").open("a", encoding="utf-8") as log:
            log.write(f"\n[{datetime.now():%Y-%m-%d %H:%M:%S}] {context}\n")
            log.write(traceback.format_exc())
    except Exception:
        pass


def run_gui():
    ensure_local_ollama()
    restore = None
    while True:
        # A theme switch closes the window and asks for a rebuild with the
        # new colors; ``restore`` carries the page and inputs across.
        try:
            restore = _run_window(restore)
        except Exception:
            if not restore:
                raise
            # Never let a failed restore (page, project, inputs) close the app
            # for good: log it and reopen a plain window in the new theme.
            _log_crash("Rebuilding the window after a theme switch failed")
            restore = _run_window(None)
        if not restore:
            break


def _run_window(restore=None):
    import tkinter as tk
    import tkinter.font as tkfont
    from tkinter import filedialog, messagebox, ttk

    # ---------------- palette ----------------
    # Brand palette sampled from logo.png: deep blue and teal, with light
    # blue-gray surfaces and high-contrast text for the dark interface.
    # Every color comes from the active theme (Dark or Light, mwn_app/themes.py);
    # switching themes rebuilds the window with the other palette.
    THEME = current_theme()
    T = palette(THEME)
    BG, SURF, SURF2, BORDER = T["bg"], T["surf"], T["surf2"], T["border"]
    ACCENT, ACCENT_H, ACCENT_P = T["accent"], T["accent_h"], T["accent_p"]
    FG, MUTED, DIM = T["fg"], T["muted"], T["dim"]
    OK, WARN, ERR = T["ok"], T["warn"], T["err"]
    SANS, SEMI = "Segoe UI", "Segoe UI Semibold"

    # crisp text on high-DPI screens + own taskbar identity
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MWN.MarketingAI")
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

    UI = {"s": 1.0}

    def px(n):
        return int(round(n * UI["s"]))

    action_icon_cache = {}

    def action_icon_image(name):
        size = px(18)
        key = (name, size)
        if key not in action_icon_cache:
            from PIL import Image, ImageTk

            icon_path = Path(__file__).resolve().parent / "assets" / "icons" / f"{name}.png"
            with Image.open(icon_path) as opened:
                icon = opened.convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
            action_icon_cache[key] = ImageTk.PhotoImage(icon)
        return action_icon_cache[key]

    def rrect(c, x1, y1, x2, y2, r, **kw):
        r = max(0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
        pts = [
            x1 + r,
            y1,
            x2 - r,
            y1,
            x2,
            y1,
            x2,
            y1 + r,
            x2,
            y2 - r,
            x2,
            y2,
            x2 - r,
            y2,
            x1 + r,
            y2,
            x1,
            y2,
            x1,
            y2 - r,
            x1,
            y1 + r,
            x1,
            y1,
        ]
        return c.create_polygon(pts, smooth=True, **kw)

    def dark_titlebar(win, color=BG):
        try:
            import ctypes

            win.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
            dark = ctypes.c_int(1 if THEME == "dark" else 0)
            for attr in (20, 19):  # immersive dark mode on/off
                ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(dark), 4)
            r, g, b = int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)
            cap = ctypes.c_int((b << 16) | (g << 8) | r)  # Windows 11 caption colour
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(cap), 4)
        except Exception:
            pass

    # ---------------- custom widgets ----------------
    class Btn(tk.Canvas):
        def __init__(
            self,
            parent,
            text,
            command,
            style="primary",
            padx=20,
            height=40,
            parent_bg=SURF,
            enabled=True,
        ):
            f = tkfont.Font(family=SEMI, size=10)
            w, h = f.measure(text) + px(padx) * 2, px(height)
            super().__init__(parent, width=w, height=h, bg=parent_bg, highlightthickness=0, bd=0)
            self.f, self.label, self.cmd, self.style = f, text, command, style
            self.w, self.h, self.padx = w, h, px(padx)
            self.enabled, self.hover, self.down = enabled, False, False
            self.configure(cursor="hand2" if enabled else "arrow")
            self.bind("<Enter>", lambda e: self._upd(hover=True))
            self.bind("<Leave>", lambda e: self._upd(hover=False, down=False))
            self.bind("<ButtonPress-1>", lambda e: self._upd(down=True))
            self.bind("<ButtonRelease-1>", self._release)
            self._draw()

        def _upd(self, **kw):
            for k, v in kw.items():
                setattr(self, k, v)
            self._draw()

        def _release(self, e):
            was_down = self.down
            self._upd(down=False)
            if was_down and self.enabled and 0 <= e.x <= self.w and 0 <= e.y <= self.h:
                self.cmd()

        def set_state(self, enabled):
            self.enabled = enabled
            self.hover = self.down = False
            self.configure(cursor="hand2" if enabled else "arrow")
            self._draw()

        def set_text(self, text):
            self.label = text
            self.w = self.f.measure(text) + self.padx * 2
            self.configure(width=self.w, height=self.h)
            self._draw()

        def _draw(self):
            self.delete("all")
            st, bg, fg, out = self.style, None, FG, None
            if not self.enabled:
                fg = DIM
                bg = {
                    "primary": T["btn_disabled_primary"],
                    "secondary": T["btn_disabled_secondary"],
                }.get(st)
                out = BORDER if st == "secondary" else None
            elif st == "primary":
                bg = ACCENT_P if self.down else (ACCENT_H if self.hover else ACCENT)
                fg = T["on_accent"]
            elif st == "secondary":
                bg = T["btn_secondary_hover"] if self.hover else SURF2
                out = BORDER
            else:  # ghost
                fg = FG if self.hover else MUTED
                bg = SURF2 if self.hover else None
            if bg or out:
                rrect(
                    self,
                    1,
                    1,
                    self.w - 1,
                    self.h - 1,
                    px(10),
                    fill=bg or "",
                    outline=out or "",
                    width=1,
                )
            self.create_text(self.w / 2, self.h / 2, text=self.label, fill=fg, font=self.f)

    class IconAction(tk.Canvas):
        """Compact glass-style pill action with a visible label and hover tooltip."""

        def __init__(self, parent, icon, label, tooltip, command, accent=ACCENT, parent_bg=SURF):
            self.label = label
            self.label_font = tkfont.Font(family=SANS, size=9)
            self.requested_width = max(px(94), self.label_font.measure(label) + px(44))
            self.w = self.requested_width
            self.h = px(34)
            super().__init__(
                parent,
                width=self.requested_width,
                height=self.h,
                bg=parent_bg,
                highlightthickness=0,
                bd=0,
                cursor="hand2",
            )
            self.icon_image = action_icon_image(icon)
            self.tooltip = tooltip
            self.command = command
            self.accent = accent
            self.parent_bg = parent_bg
            self.enabled = True
            self.hover = False
            self.down = False
            self._tooltip_window = None
            self._tooltip_after = None
            self._close_after = None
            self.bind("<Enter>", self._on_enter)
            self.bind("<Leave>", self._on_leave)
            self.bind("<ButtonPress-1>", self._on_press)
            self.bind("<ButtonRelease-1>", self._on_release)
            self.bind("<Configure>", self._on_configure, add="+")
            self._draw()

        def _on_configure(self, event):
            self.w, self.h = event.width, event.height
            self._draw()

        def set_state(self, enabled):
            self.enabled = bool(enabled)
            self.hover = self.down = False
            self.configure(cursor="hand2" if self.enabled else "arrow")
            self._draw()

        def set_command(self, command):
            self.command = command

        def _on_enter(self, _event=None):
            self.hover = True
            self._draw()
            self._cancel_tooltip_timer("close")
            self._cancel_tooltip_timer("show")
            self._tooltip_after = self.after(420, self._show_tooltip)

        def _on_leave(self, _event=None):
            self.hover = self.down = False
            self._draw()
            self._cancel_tooltip_timer("show")
            self._schedule_tooltip_close()

        def _on_press(self, event):
            if self.enabled and 0 <= event.x <= self.w and 0 <= event.y <= self.h:
                self.down = True
                self._draw()

        def _on_release(self, event):
            invoke = (
                self.down and self.enabled and 0 <= event.x <= self.w and 0 <= event.y <= self.h
            )
            self.down = False
            self._draw()
            if invoke:
                self.command()

        def _cancel_tooltip_timer(self, which):
            key = "_tooltip_after" if which == "show" else "_close_after"
            callback_id = getattr(self, key)
            if callback_id is not None:
                try:
                    self.after_cancel(callback_id)
                except tk.TclError:
                    pass
                setattr(self, key, None)

        def _schedule_tooltip_close(self, _event=None):
            self._cancel_tooltip_timer("close")
            self._close_after = self.after(220, self._hide_tooltip)

        def _hide_tooltip(self):
            self._cancel_tooltip_timer("close")
            tip = self._tooltip_window
            self._tooltip_window = None
            if tip is not None:
                try:
                    tip.destroy()
                except tk.TclError:
                    pass

        def _show_tooltip(self):
            self._tooltip_after = None
            if not self.hover or not self.winfo_exists():
                return
            self._hide_tooltip()
            tip = tk.Toplevel(self.winfo_toplevel())
            tip.overrideredirect(True)
            tip.configure(bg=BORDER)
            self._tooltip_window = tip
            label = tk.Label(
                tip,
                text=self.tooltip,
                bg=T["tip_bg"],
                fg=FG,
                font=(SANS, 9),
                padx=px(9),
                pady=px(5),
                highlightthickness=1,
                highlightbackground=self.accent,
            )
            label.pack(padx=1, pady=1)
            tip.bind("<Enter>", lambda _event: self._cancel_tooltip_timer("close"))
            tip.bind("<Leave>", self._schedule_tooltip_close)
            tip.update_idletasks()
            tip_width, tip_height = tip.winfo_reqwidth(), tip.winfo_reqheight()
            screen_width, screen_height = tip.winfo_screenwidth(), tip.winfo_screenheight()
            x = self.winfo_rootx() + (self.winfo_width() - tip_width) // 2
            y = self.winfo_rooty() + self.winfo_height() + px(5)
            x = max(px(6), min(x, screen_width - tip_width - px(6)))
            if y + tip_height > screen_height - px(6):
                y = max(px(6), self.winfo_rooty() - tip_height - px(5))
            tip.geometry(f"+{x}+{y}")

        def _draw(self):
            self.delete("all")
            base = T["pill"] if self.enabled else T["pill_disabled"]
            outline = self.accent if self.hover and self.enabled else T["pill_outline"]
            fill = T["pill_hover"] if self.hover and self.enabled else base
            if self.down and self.enabled:
                fill = T["pill_down"]
            rrect(
                self,
                px(1),
                px(1),
                self.w - px(1),
                self.h - px(1),
                self.h / 2,
                fill=fill,
                outline=outline,
                width=2 if self.hover and self.enabled else 1,
            )
            p = px
            badge = self.accent if self.enabled else T["badge_disabled"]
            self.create_oval(
                p(7), self.h / 2 - p(9), p(25), self.h / 2 + p(9), fill=badge, outline=""
            )
            self.create_image(p(16), self.h / 2, image=self.icon_image)
            self.create_text(
                p(32),
                self.h / 2,
                text=self.label,
                anchor="w",
                fill=FG if self.enabled else DIM,
                font=self.label_font,
            )

    class MenuAction:
        """An action of a clip card's "More" menu, with IconAction's switches."""

        def __init__(self, label, command=None):
            self.label, self.command, self.enabled = label, command, True

        def set_state(self, enabled):
            self.enabled = bool(enabled)

        def set_command(self, command):
            self.command = command

        def item(self):
            return self.label, self.command if self.enabled else None

    class Chip(tk.Canvas):
        def __init__(self, parent, parent_bg=BG):
            super().__init__(
                parent, width=px(10), height=px(30), bg=parent_bg, highlightthickness=0, bd=0
            )
            self.f = tkfont.Font(family=SANS, size=9)

        def set(self, text, color):
            w, h = self.f.measure(text) + px(46), px(30)
            self.configure(width=w, height=h)
            self.delete("all")
            rrect(self, 1, 1, w - 1, h - 1, h / 2, fill=SURF2, outline=BORDER)
            r, cx = px(4), px(17)
            self.create_oval(cx - r, h / 2 - r, cx + r, h / 2 + r, fill=color, outline="")
            self.create_text(px(30), h / 2, text=text, anchor="w", fill=FG, font=self.f)

    class Progress(tk.Canvas):
        def __init__(self, parent, parent_bg=SURF):
            super().__init__(parent, height=px(10), bg=parent_bg, highlightthickness=0, bd=0)
            self.cur = self.target = 0.0
            self.bind("<Configure>", lambda e: self._draw())
            self._tick()

        def set(self, v, instant=False):
            self.target = max(0.0, min(100.0, float(v)))
            if instant:
                self.cur = self.target
                self._draw()

        def _tick(self):
            if abs(self.target - self.cur) > 0.05:
                self.cur += (self.target - self.cur) * 0.22
                self._draw()
            self.after(30, self._tick)

        def _draw(self):
            self.delete("all")
            w, h = self.winfo_width(), self.winfo_height()
            if w < 4:
                return
            rrect(self, 0, 0, w, h, h / 2, fill=SURF2, outline="")
            fw = w * self.cur / 100
            if fw > 1:
                rrect(self, 0, 0, max(fw, h), h, h / 2, fill=ACCENT, outline="")

    class Steps(tk.Canvas):
        NAMES = ["Fetch audio", "Transcribe", "Save files"]

        def __init__(self, parent, parent_bg=SURF):
            super().__init__(parent, height=px(34), bg=parent_bg, highlightthickness=0, bd=0)
            self.phase = 0
            self.f = tkfont.Font(family=SANS, size=10)
            self.fb = tkfont.Font(family=SEMI, size=9)
            self.bind("<Configure>", lambda e: self._draw())

        def set(self, phase):
            self.phase = phase
            self._draw()

        def _draw(self):
            self.delete("all")
            w, h = self.winfo_width(), self.winfo_height()
            if w < 10:
                return
            n, r, cy = len(self.NAMES), px(11), h / 2
            seg = w / n
            for i, name in enumerate(self.NAMES):
                done, active = self.phase > i + 1, self.phase == i + 1
                col = OK if done else (ACCENT if active else BORDER)
                cx = i * seg + r + 2
                self.create_oval(
                    cx - r,
                    cy - r,
                    cx + r,
                    cy + r,
                    fill=col if (done or active) else SURF2,
                    outline=col,
                )
                self.create_text(
                    cx,
                    cy,
                    text="\u2713" if done else str(i + 1),
                    font=self.fb,
                    fill=T["on_accent"] if (done or active) else DIM,
                )
                self.create_text(
                    cx + r + px(9),
                    cy,
                    text=name,
                    anchor="w",
                    font=self.f,
                    fill=FG if (done or active) else DIM,
                )
                if i < n - 1:
                    x1 = cx + r + px(9) + self.f.measure(name) + px(14)
                    x2 = (i + 1) * seg + 2 - px(12)
                    if x2 > x1:
                        self.create_line(x1, cy, x2, cy, fill=OK if done else BORDER, width=2)

    def make_icon():
        image = tk.PhotoImage(file=str((PROJECT_DIR / "logo.png")))
        target = max(1, px(48))
        factor = max(1, (max(image.width(), image.height()) + target - 1) // target)
        return image.subsample(factor, factor) if factor > 1 else image

    def app_icon_ico():
        """``logo.png`` as a multi-size .ico, built once into runtime/cache."""
        logo = PROJECT_DIR / "logo.png"
        ico = PROJECT_DIR / "runtime" / "cache" / "mwn_app_icon.ico"
        if ico.is_file() and ico.stat().st_mtime >= logo.stat().st_mtime:
            return ico
        from PIL import Image

        with Image.open(logo) as opened:
            image = opened.convert("RGBA")
        side = max(image.size)
        square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        square.paste(image, ((side - image.width) // 2, (side - image.height) // 2))
        ico.parent.mkdir(parents=True, exist_ok=True)
        square.save(
            ico,
            format="ICO",
            sizes=[
                (16, 16),
                (20, 20),
                (24, 24),
                (32, 32),
                (40, 40),
                (48, 48),
                (64, 64),
                (256, 256),
            ],
        )
        return ico

    def set_taskbar_icon(window):
        """Give a top-level window its own big and small icon (WM_SETICON).

        Tk's ``iconphoto`` only changes the shared window-class icon. After a
        theme switch the rebuilt window can start out pointing at the previous
        window's freed icon, and the taskbar then falls back to the Python
        icon. Setting the icon on the window itself makes the taskbar update.

        Tk only creates the real (taskbar) window when it is first shown, so
        the icon is applied on ``<Map>``, not right away.
        """
        if sys.platform != "win32":
            return
        try:
            import ctypes
            from ctypes import wintypes

            ico = str(app_icon_ico())
            user32 = ctypes.windll.user32
            user32.LoadImageW.restype = wintypes.HANDLE
            user32.LoadImageW.argtypes = [
                wintypes.HINSTANCE,
                wintypes.LPCWSTR,
                wintypes.UINT,
                ctypes.c_int,
                ctypes.c_int,
                wintypes.UINT,
            ]
            user32.SendMessageW.restype = wintypes.LPARAM
            user32.SendMessageW.argtypes = [
                wintypes.HWND,
                wintypes.UINT,
                wintypes.WPARAM,
                wintypes.LPARAM,
            ]
            handles = []
            # ICON_BIG = 1 (SM_CXICON = 11), ICON_SMALL = 0 (SM_CXSMICON = 49)
            for which, metric in ((1, 11), (0, 49)):
                size = user32.GetSystemMetrics(metric)
                # IMAGE_ICON = 1, LR_LOADFROMFILE = 0x10
                handle = user32.LoadImageW(None, ico, 1, size, size, 0x10)
                if handle:
                    handles.append((which, handle))
            if not handles:
                return
            # Keep the icon handles alive for as long as the window exists.
            window._taskbar_icon_handles = handles
        except Exception:
            return

        def apply_icon(event=None):
            if event is not None and event.widget is not window:
                return
            try:
                hwnd = int(window.wm_frame(), 16)
                for which, handle in handles:
                    user32.SendMessageW(hwnd, 0x80, which, handle)  # WM_SETICON
            except Exception:
                pass

        window.bind("<Map>", apply_icon, add="+")
        if window.winfo_ismapped():
            apply_icon()

    def dark_dialog(parent, title, message, kind="error"):
        d = tk.Toplevel(parent)
        d.withdraw()
        d.title(title)
        d.configure(bg=SURF)
        d.transient(parent)
        d.resizable(False, False)
        body = tk.Frame(d, bg=SURF, padx=px(28), pady=px(24))
        body.pack()
        row = tk.Frame(body, bg=SURF)
        row.pack(anchor="w")
        ic = tk.Canvas(row, width=px(40), height=px(40), bg=SURF, highlightthickness=0)
        col = ERR if kind == "error" else WARN
        ic.create_oval(2, 2, px(40) - 2, px(40) - 2, fill=col, outline="")
        ic.create_text(
            px(20), px(20), text="!" if kind != "info" else "i", fill=BG, font=(SANS, 16, "bold")
        )
        ic.pack(side="left", anchor="n")
        tk.Label(
            row, text=message, bg=SURF, fg=FG, font=(SANS, 10), justify="left", wraplength=px(400)
        ).pack(side="left", padx=(px(16), 0))
        bf = tk.Frame(body, bg=SURF)
        bf.pack(fill="x", pady=(px(22), 0))
        Btn(bf, "OK", d.destroy, "primary", padx=34, height=38, parent_bg=SURF).pack(side="right")
        d.update_idletasks()
        x = parent.winfo_rootx() + (parent.winfo_width() - d.winfo_reqwidth()) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - d.winfo_reqheight()) // 2
        d.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        d.deiconify()
        dark_titlebar(d, SURF)
        d.bind("<Return>", lambda e: d.destroy())
        d.bind("<Escape>", lambda e: d.destroy())
        d.grab_set()
        d.focus_set()
        parent.wait_window(d)

    def card(parent, pad_y=18):
        outer = tk.Frame(parent, bg=SURF, highlightbackground=BORDER, highlightthickness=1, bd=0)
        inner = tk.Frame(outer, bg=SURF)
        inner.pack(fill="both", expand=True, padx=px(22), pady=px(pad_y))
        return outer, inner

    def section_header(parent, breadcrumb, title, subtitle, title_badge=None):
        shell = tk.Frame(parent, bg=BG)
        shell.pack(fill="x")
        header = tk.Frame(shell, bg=BG, height=px(52))
        header.pack(fill="x", padx=px(26), pady=(px(10), px(10)))
        header.pack_propagate(False)
        tk.Frame(header, bg=ACCENT, width=px(4), height=px(52)).pack(
            side="left", fill="y", padx=(0, px(14))
        )
        title_group = tk.Frame(header, bg=BG)
        title_group.pack(side="left", fill="x", expand=True)
        tk.Label(
            title_group,
            text=breadcrumb,
            anchor="w",  # a narrow window shortens the end, not both sides
            bg=BG,
            fg=ACCENT_H,
            font=(SEMI, 8),
        ).pack(anchor="w")
        title_row = tk.Frame(title_group, bg=BG)
        title_row.pack(anchor="w", pady=(px(2), 0))
        tk.Label(title_row, text=title, bg=BG, fg=FG, font=(SEMI, 19)).pack(side="left")
        if title_badge is not None:
            tk.Label(
                title_row,
                text=title_badge,
                bg=T["badge_bg"],
                fg=T["badge_fg"],
                font=(SEMI, 9),
                padx=px(9),
                pady=px(3),
            ).pack(side="left", padx=(px(11), 0), pady=(px(4), 0))
        tk.Label(
            title_group,
            text=subtitle,
            bg=BG,
            fg=MUTED,
            font=(SANS, 9),
            wraplength=px(720),
            justify="left",
        ).pack(anchor="w")
        return header, title_row

    # ---------------- application ----------------
    class App(tk.Tk):
        def __init__(self, restore=None):
            super().__init__()
            self.restore = restore or {}
            self.restart_state = None
            UI["s"] = max(1.0, self.winfo_fpixels("1i") / 96.0)
            self.title(APP_NAME)
            self.configure(bg=BG)
            logical_width = max(640, min(1120, int((self.winfo_screenwidth() - 80) / UI["s"])))
            logical_height = max(600, min(840, int((self.winfo_screenheight() - 100) / UI["s"])))
            self.geometry(f"{px(logical_width)}x{px(logical_height)}")
            if not self.restore:
                # Opens maximized (2.9.14); the size above is what the restore
                # button returns to. A Dark/Light switch keeps the window's
                # current state instead (see _restore_after_theme_switch).
                try:
                    self.state("zoomed")
                except tk.TclError:
                    pass
            self.minsize(px(min(860, logical_width)), px(min(600, logical_height)))
            try:
                self._icon = make_icon()
                self.iconphoto(True, self._icon)
            except Exception:
                pass
            set_taskbar_icon(self)
            self.q = queue.Queue()
            self.cancel = threading.Event()
            self.proc = None
            # Project folder of a running Create/Redo clips job (None otherwise).
            self.clip_job_project = None
            self.clip_job_view = None
            # Caption-editor re-transcriptions that have Whisper loaded in
            # this process right now. Clip jobs wait until this is zero.
            self.whisper_jobs = 0
            self.whisper_lock = threading.Lock()
            # ChatGPT, image or Instagram requests running in this process.
            self.background_requests = 0
            self.open_menu = None
            self.spending_accepted = None  # (month, limit) the user said yes to
            self.app_busy = False
            self.finished = True
            self.cancelled = False
            self.last_txt = None
            self.last_title = ""
            self.url = tk.StringVar()
            self.lang = tk.StringVar(value="Auto-detect")
            self.task = tk.StringVar(value=list(TASKS)[0])
            # Every transcription-page option starts checked.
            self.make_clips = tk.BooleanVar(value=True)
            self.allow_longer_clips = tk.BooleanVar(value=True)
            self.random_caption_styles = tk.BooleanVar(value=random_caption_styles_enabled())
            self.status = tk.StringVar(value=self._initial_status())
            self._styles()
            self._build()
            self._restore_after_theme_switch()
            self.after(30, lambda: dark_titlebar(self, BG))
            self.after(100, self._pump)
            self.protocol("WM_DELETE_WINDOW", self._close)

        # ---------- styles ----------
        def _styles(self):
            st = ttk.Style(self)
            st.theme_use("clam")
            st.configure(
                "Dark.TCombobox",
                fieldbackground=SURF2,
                background=SURF2,
                foreground=FG,
                arrowcolor=MUTED,
                bordercolor=BORDER,
                lightcolor=SURF2,
                darkcolor=SURF2,
                padding=(px(10), px(8)),
                relief="flat",
                selectbackground=SURF2,
                selectforeground=FG,
                arrowsize=px(16),
            )
            st.map(
                "Dark.TCombobox",
                fieldbackground=[("readonly", SURF2)],
                foreground=[("readonly", FG)],
                selectbackground=[("readonly", SURF2)],
                selectforeground=[("readonly", FG)],
                bordercolor=[("focus", ACCENT), ("hover", DIM)],
                arrowcolor=[("hover", FG)],
            )
            self.option_add("*TCombobox*Listbox.background", SURF2)
            self.option_add("*TCombobox*Listbox.foreground", FG)
            self.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
            self.option_add("*TCombobox*Listbox.selectForeground", T["on_accent"])
            self.option_add("*TCombobox*Listbox.font", (SANS, 10))
            self.option_add("*TCombobox*Listbox.borderWidth", 0)
            st.layout(
                "Dark.Vertical.TScrollbar",
                [
                    (
                        "Vertical.Scrollbar.trough",
                        {
                            "sticky": "ns",
                            "children": [
                                ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})
                            ],
                        },
                    )
                ],
            )
            st.configure(
                "Dark.Vertical.TScrollbar",
                troughcolor=SURF2,
                background=BORDER,
                bordercolor=SURF2,
                lightcolor=BORDER,
                darkcolor=BORDER,
                gripcount=0,
                width=px(12),
            )
            st.map("Dark.Vertical.TScrollbar", background=[("active", DIM), ("pressed", MUTED)])
            st.configure(
                "Workspace.TNotebook",
                background=BG,
                borderwidth=0,
                bordercolor=BG,
                lightcolor=BG,
                darkcolor=BG,
                focuscolor=BG,
                relief="flat",
                padding=0,
                tabmargins=0,
            )
            # The workspace has its own compact navigation row. Keep notebook
            # pages for their existing lifecycle, but remove the platform tab
            # chrome that produced the bright outline on Windows.
            st.layout("Workspace.TNotebook.Tab", [])
            st.configure(
                "Workspace.TNotebook.Tab",
                background=BG,
                foreground=MUTED,
                bordercolor=BG,
                lightcolor=BG,
                darkcolor=BG,
                focuscolor=BG,
                padding=0,
                borderwidth=0,
                font=(SEMI, 9),
            )
            st.map(
                "Workspace.TNotebook.Tab",
                background=[("selected", SURF2), ("active", SURF)],
                foreground=[("selected", T["highlight_fg"]), ("active", FG)],
                bordercolor=[("selected", BG), ("active", BG), ("!disabled", BG)],
                lightcolor=[("selected", BG), ("active", BG), ("!disabled", BG)],
                darkcolor=[("selected", BG), ("active", BG), ("!disabled", BG)],
                focuscolor=[("selected", BG), ("active", BG), ("!disabled", BG)],
            )
            st.configure(
                "Dark.Horizontal.TProgressbar",
                troughcolor=SURF2,
                background=ACCENT,
                bordercolor=BORDER,
                lightcolor=ACCENT_H,
                darkcolor=ACCENT,
                thickness=px(12),
            )

        # ---------- layout ----------
        def _build(self):
            self.workspace_nav = tk.Frame(self, bg=BG)
            self.workspace_nav.pack(fill="x", padx=px(24), pady=(px(10), px(5)))
            self.workspace_divider = tk.Frame(self, bg=T["divider"], height=px(1))
            self.workspace_divider.pack(fill="x", padx=px(24), pady=(0, px(4)))
            self.notebook = ttk.Notebook(
                self, style="Workspace.TNotebook", takefocus=False, padding=0
            )
            self.notebook.pack(fill="both", expand=True, padx=0, pady=0)
            self.home_page = tk.Frame(self.notebook, bg=BG)
            self.clips_page = tk.Frame(self.notebook, bg=BG)
            self.projects_page = tk.Frame(self.notebook, bg=BG)
            self.setup_page = tk.Frame(self.notebook, bg=BG)
            self.notebook.add(self.home_page, text="  Create  ")
            self.notebook.add(self.clips_page, text=f"  {STUDIO_NAME}  ")
            self.notebook.add(self.projects_page, text="  Projects  ")
            self.notebook.add(self.setup_page, text="  Setup  ")
            self.notebook.bind("<<NotebookTabChanged>>", self._workspace_tab_changed, add="+")
            self.workspace_nav_buttons = {}
            for page, label in (
                (self.home_page, "Create"),
                (self.clips_page, STUDIO_NAME),
                (self.projects_page, "Projects"),
                (self.setup_page, "Setup"),
            ):
                button = Btn(
                    self.workspace_nav,
                    label,
                    lambda target=page: self._select_workspace(target),
                    "ghost",
                    padx=15,
                    height=34,
                    parent_bg=BG,
                )
                button.pack(side="left", padx=(0, px(6)))
                self.workspace_nav_buttons[page] = button
            # Dark / Light switch, at the top of every page.
            theme_switch = tk.Frame(self.workspace_nav, bg=BG)
            theme_switch.pack(side="right")
            tk.Label(theme_switch, text="Theme", bg=BG, fg=MUTED, font=(SANS, 9)).pack(
                side="left", padx=(0, px(8))
            )
            self.theme_buttons = {}
            for name in ("dark", "light"):
                theme_button = Btn(
                    theme_switch,
                    THEME_LABELS[name],
                    lambda chosen=name: self._switch_theme(chosen),
                    "primary" if name == THEME else "secondary",
                    padx=14,
                    height=32,
                    parent_bg=BG,
                )
                theme_button.pack(side="left", padx=(px(4), 0))
                self.theme_buttons[name] = theme_button
            self._sync_workspace_nav()

            def focus_source_url(_event=None):
                self.entry.focus_set()
                self.entry.selection_range(0, "end")
                return "break"

            self.bind_all("<Control-Key-1>", lambda _event: self._select_workspace(self.home_page))
            self.bind_all("<Control-Key-2>", lambda _event: self._select_workspace(self.clips_page))
            self.bind_all(
                "<Control-Key-3>", lambda _event: self._select_workspace(self.projects_page)
            )
            self.bind_all("<Control-Key-4>", lambda _event: self._select_workspace(self.setup_page))
            self.bind_all(
                "<Control-Key-l>",
                focus_source_url,
            )

            main = tk.Frame(self.home_page, bg=BG)
            main.pack(fill="both", expand=True)
            head, _ = section_header(
                main,
                "MWN  /  CREATE",
                "Create",
                "Transcribe talks locally and prepare share-ready clips.",
            )
            chips = tk.Frame(head, bg=BG)
            chips.pack(side="right")
            self.chip_dev = Chip(chips)
            self.chip_dev.pack(side="right", padx=(px(8), 0))
            self.chip_model = Chip(chips)
            self.chip_model.pack(side="right")
            self.chip_dev.set("Device: auto-detect", DIM)
            self._model_chip()
            content = tk.Frame(main, bg=BG)
            content.pack(fill="both", expand=True, padx=px(26), pady=(0, px(18)))

            # source card: kept compact (title line, one input row, one options
            # line) so the transcript card below gets most of the height.
            c1, i1 = card(content, pad_y=12)
            c1.pack(fill="x", pady=(px(14), px(12)))

            def hover_hint(widget, text):
                tip = [None]

                def show(_event=None):
                    hide()
                    window = tk.Toplevel(widget)
                    window.overrideredirect(True)
                    window.configure(bg=BORDER)
                    tk.Label(
                        window,
                        text=text,
                        bg=T["tip_bg"],
                        fg=FG,
                        font=(SANS, 9),
                        padx=px(9),
                        pady=px(5),
                    ).pack(padx=1, pady=1)
                    window.geometry(
                        f"+{widget.winfo_rootx()}+{widget.winfo_rooty() + widget.winfo_height() + px(4)}"
                    )
                    tip[0] = window

                def hide(_event=None):
                    if tip[0] is not None:
                        try:
                            tip[0].destroy()
                        except tk.TclError:
                            pass
                        tip[0] = None

                widget.bind("<Enter>", show, add="+")
                widget.bind("<Leave>", hide, add="+")
                widget.bind("<ButtonPress>", hide, add="+")

            title_row = tk.Frame(i1, bg=SURF)
            title_row.pack(fill="x")
            tk.Label(title_row, text="Start with a video", bg=SURF, fg=FG, font=(SEMI, 12)).pack(
                side="left"
            )
            tk.Label(
                title_row,
                text="Transcription runs locally; clip creation is optional.",
                bg=SURF,
                fg=MUTED,
                font=(SANS, 9),
            ).pack(side="left", padx=(px(12), 0), pady=(px(3), 0))

            # One row: URL box, language, task, and the action buttons.
            row = tk.Frame(i1, bg=SURF)
            row.pack(fill="x", pady=(px(8), 0))
            ef = tk.Frame(row, bg=SURF2, highlightbackground=BORDER, highlightthickness=1, bd=0)
            ef.pack(side="left", fill="x", expand=True)
            self.entry = tk.Entry(
                ef,
                textvariable=self.url,
                bg=SURF2,
                fg=FG,
                insertbackground=FG,
                relief="flat",
                bd=0,
                highlightthickness=0,
                font=(SANS, 11),
                selectbackground=ACCENT,
                selectforeground=T["on_accent"],
            )
            self.entry.pack(fill="x", expand=True, padx=px(12), ipady=px(7))
            # Hint shown inside the empty box (replaces the "YOUTUBE URL" label).
            url_hint = tk.Label(
                ef, text="Paste a YouTube URL", bg=SURF2, fg=DIM, font=(SANS, 11), cursor="xterm"
            )

            def refresh_url_hint(*_args):
                if self.url.get() or self.focus_get() is self.entry:
                    url_hint.place_forget()
                else:
                    url_hint.place(x=px(12), rely=0.5, anchor="w")

            def focus_entry(_event=None):
                self.entry.focus_set()

            url_hint.bind("<Button-1>", focus_entry)
            self.url.trace_add("write", refresh_url_hint)

            def entry_focus(focused):
                ef.configure(highlightbackground=ACCENT if focused else BORDER)
                refresh_url_hint()

            self.entry.bind("<FocusIn>", lambda e: entry_focus(True))
            self.entry.bind("<FocusOut>", lambda e: entry_focus(False))
            self.entry.bind("<Return>", lambda e: self.start())
            refresh_url_hint()

            cb1 = ttk.Combobox(
                row,
                textvariable=self.lang,
                values=list(LANGUAGES),
                state="readonly",
                width=12,
                style="Dark.TCombobox",
                font=(SANS, 10),
            )
            cb1.pack(side="left", padx=(px(10), 0), ipady=px(4))
            hover_hint(cb1, "Language of the video (Auto-detect works for most talks)")
            cb2 = ttk.Combobox(
                row,
                textvariable=self.task,
                values=list(TASKS),
                state="readonly",
                width=28,  # fits "Transcribe (original language)"
                style="Dark.TCombobox",
                font=(SANS, 10),
            )
            cb2.pack(side="left", padx=(px(8), 0), ipady=px(4))
            hover_hint(cb2, "Task: transcribe in the original language, or translate")
            for cb in (cb1, cb2):
                cb.bind("<<ComboboxSelected>>", lambda e, c=cb: c.selection_clear())
            Btn(row, "Paste", self._paste, "secondary", padx=16, height=36).pack(
                side="left", padx=(px(10), 0)
            )
            self.start_btn = Btn(row, "Transcribe", self.start, "primary", padx=22, height=36)
            self.start_btn.pack(side="left", padx=(px(8), 0))
            self.cancel_btn = Btn(
                row, "Cancel", self._cancel, "ghost", padx=14, height=36, enabled=False
            )
            self.cancel_btn.pack(side="left", padx=(px(4), 0))

            # Clip options on one line: the main switch, then the options it
            # controls (greyed out while it is off). Explanations on hover.
            clip_options = tk.Frame(i1, bg=SURF)
            clip_options.pack(fill="x", pady=(px(8), 0))

            def option(text, variable, hint, command=None, font=(SANS, 10)):
                check = tk.Checkbutton(
                    clip_options,
                    text=text,
                    variable=variable,
                    command=command,
                    bg=SURF,
                    fg=FG,
                    activebackground=SURF,
                    activeforeground=FG,
                    disabledforeground=T["disabled_fg"],
                    selectcolor=SURF2,
                    font=font,
                    bd=0,
                    highlightthickness=0,
                    cursor="hand2",
                )
                check.pack(side="left", padx=(0, px(18)))
                hover_hint(check, hint)
                return check

            self.make_clips_check = option(
                "Create Instagram clips",
                self.make_clips,
                "After transcription, AI keeps every clip scoring 60%+ (up to 15)",
                self._toggle_clip_options,
                font=(SEMI, 10),
            )
            tk.Frame(clip_options, bg=T["line"], width=1, height=px(18)).pack(
                side="left", padx=(0, px(18))
            )
            self.longer_check = option(
                f"Allow longer clips ({LONG_CLIP_SECONDS} sec)",
                self.allow_longer_clips,
                f"Clips can run up to {LONG_CLIP_SECONDS} seconds instead of the usual 60, "
                "so whole stories fit",
            )
            self.random_styles_check = option(
                "Random caption styles",
                self.random_caption_styles,
                "A different readable color, font and look for each clip",
                self._random_caption_styles_toggled,
            )
            self._toggle_clip_options()

            # progress card
            c2, i2 = card(content)
            c2.pack(fill="x", pady=(0, px(14)))
            self.steps = Steps(i2)
            self.steps.pack(fill="x")
            srow = tk.Frame(i2, bg=SURF)
            srow.pack(fill="x", pady=(px(10), px(10)))
            tk.Label(
                srow,
                textvariable=self.status,
                bg=SURF,
                fg=FG,
                font=(SANS, 10),
                anchor="w",
                justify="left",
            ).pack(side="left")
            self.pct = tk.Label(srow, text="", bg=SURF, fg=ACCENT_H, font=(SEMI, 10))
            self.pct.pack(side="right")
            self.bar = Progress(i2)
            self.bar.pack(fill="x")

            # transcript card
            c3, i3 = card(content)
            c3.pack(fill="both", expand=True)
            top = tk.Frame(i3, bg=SURF)
            top.pack(fill="x", pady=(0, px(12)))
            tk.Label(top, text="Transcript", bg=SURF, fg=FG, font=(SEMI, 13)).pack(side="left")
            self.meta = tk.Label(top, text="", bg=SURF, fg=MUTED, font=(SANS, 9))
            self.meta.pack(side="left", padx=(px(12), 0))
            self.open_folder_btn = Btn(
                top, "Open folder", self._open_folder, "ghost", padx=14, height=34, enabled=False
            )
            self.open_folder_btn.pack(side="right")
            self.save_as_btn = Btn(
                top,
                "Save as\u2026",
                self._save_as,
                "secondary",
                padx=14,
                height=34,
                enabled=False,
            )
            self.save_as_btn.pack(side="right", padx=(0, px(8)))
            self.copy_transcript_btn = Btn(
                top,
                "Copy",
                self._copy,
                "secondary",
                padx=16,
                height=34,
                enabled=False,
            )
            self.copy_transcript_btn.pack(side="right", padx=(0, px(8)))

            tw = tk.Frame(i3, bg=SURF2, highlightbackground=BORDER, highlightthickness=1, bd=0)
            tw.pack(fill="both", expand=True)
            self.text = tk.Text(
                tw,
                wrap="word",
                bg=SURF2,
                fg=FG,
                insertbackground=FG,
                relief="flat",
                bd=0,
                highlightthickness=0,
                font=(SANS, 11),
                padx=px(18),
                pady=px(14),
                spacing1=px(2),
                spacing2=px(4),
                spacing3=px(8),
                selectbackground=ACCENT,
                selectforeground=T["on_accent"],
            )
            sb = ttk.Scrollbar(
                tw, orient="vertical", command=self.text.yview, style="Dark.Vertical.TScrollbar"
            )
            self.text.configure(yscrollcommand=sb.set)
            sb.pack(side="right", fill="y")
            self.text.pack(side="left", fill="both", expand=True)
            self.empty = tk.Label(
                self.text,
                text="Your transcript will appear here",
                bg=SURF2,
                fg=DIM,
                font=(SANS, 11),
            )
            self._refresh_empty()

            # footer
            foot = tk.Frame(content, bg=BG)
            foot.pack(fill="x", pady=(px(12), 0))
            tk.Label(
                foot,
                text="Runs on this PC  ·  Files stay in the app's folder",
                bg=BG,
                fg=DIM,
                font=(SANS, 9),
            ).pack(side="left")
            tk.Label(
                foot,
                text="Ctrl+L URL  ·  Ctrl+1–4 tabs",
                bg=BG,
                fg=DIM,
                font=(SANS, 8),
            ).pack(side="left", padx=(px(14), 0))

            self._build_setup_page()
            self._show_clip_welcome()
            self._show_projects(select=False)

        def _show_clip_welcome(self):
            """Empty studio: shown at start and after its project is deleted."""
            for child in self.clips_page.winfo_children():
                child.destroy()
            self.clips_view = None
            self.clips_project_dir = None
            self.clip_job_view = None
            self.notebook.tab(self.clips_page, text=f"  {STUDIO_NAME}  ")
            clip_welcome = tk.Frame(
                self.clips_page,
                bg=BG,
            )
            clip_welcome.pack(fill="both", expand=True)
            clip_head, _ = section_header(
                clip_welcome,
                STUDIO_BREADCRUMB,
                "Your projects will appear here",
                "Open a saved project or start a transcription. Every transcription is saved "
                "as a project, and you can create reels from it at any time.",
            )
            Btn(
                clip_head,
                "New transcription",
                lambda: self.notebook.select(self.home_page),
                "primary",
                height=36,
                parent_bg=BG,
            ).pack(side="right")
            Btn(
                clip_head,
                "Browse projects",
                self._show_projects,
                "secondary",
                height=36,
                parent_bg=BG,
            ).pack(side="right", padx=(0, px(8)))

        def _clips_show_deleted_project(self, deleted=None):
            """True when the studio shows clips of ``deleted`` (or of any project
            folder that no longer exists, e.g. removed in File Explorer)."""
            shown = getattr(self, "clips_project_dir", None)
            if not shown:
                return False
            shown = Path(shown)
            if deleted is not None:
                try:
                    return shown.resolve() == Path(deleted).resolve()
                except OSError:
                    return str(shown) == str(deleted)
            return not shown.exists()

        def _switch_theme(self, name):
            """Save the Dark/Light choice and rebuild the window in its colors."""
            if name == THEME:
                return
            if self.app_busy or (self.proc is not None and self.proc.poll() is None):
                self._alert(
                    "Finish or cancel the current transcription before switching the theme.",
                    "info",
                )
                return
            # The window is rebuilt: an open Clip editor would lose its link
            # to the app (and any save in progress).
            if any(
                session["process"].poll() is None
                for session in getattr(self, "clip_editors", {}).values()
            ):
                self._alert("Close the Clip editor window before switching the theme.", "info")
                return
            save_settings(theme=name)
            pages = {
                str(self.home_page): "home",
                str(self.clips_page): "clips",
                str(self.projects_page): "projects",
                str(self.setup_page): "setup",
            }
            self.restart_state = {
                "page": pages.get(self.notebook.select(), "home"),
                "clips_project_dir": getattr(self, "clips_project_dir", None),
                "url": self.url.get(),
                "lang": self.lang.get(),
                "task": self.task.get(),
                "make_clips": bool(self.make_clips.get()),
                "allow_longer_clips": bool(self.allow_longer_clips.get()),
                "geometry": self.geometry(),
                "zoomed": self.state() == "zoomed",
            }
            # Stop this window's timers (progress animation, event pump) so
            # none fire after it closes.
            # (Tcl-level cancel: tkinter's after_cancel also deletes the callback
            # command, which destroy() then tries to delete again and fails.)
            for pending in self.tk.splitlist(self.tk.call("after", "info")):
                try:
                    self.tk.call("after", "cancel", pending)
                except tk.TclError:
                    pass
            self.destroy()

        def _restore_after_theme_switch(self):
            """Return to the page, project and inputs from before a theme switch."""
            state = self.restore
            if not state:
                return
            for name in ("url", "lang", "task"):
                if state.get(name) is not None:
                    getattr(self, name).set(state[name])
            for name in ("make_clips", "allow_longer_clips"):
                if name in state:
                    getattr(self, name).set(bool(state[name]))
            self._toggle_clip_options()
            if state.get("geometry"):
                self.geometry(state["geometry"])
            if state.get("zoomed"):
                self.state("zoomed")
            project_dir = state.get("clips_project_dir")
            if project_dir and (Path(project_dir) / "project.json").exists():
                self._open_project({"_dir": project_dir})
            page = {
                "home": self.home_page,
                "clips": self.clips_page,
                "projects": self.projects_page,
                "setup": self.setup_page,
            }.get(state.get("page"), self.home_page)
            self.notebook.select(page)
            self._sync_workspace_nav()

        def _select_workspace(self, page):
            current = self.notebook.select()
            if page is self.projects_page and current == str(page):
                self._show_projects(select=False)
            else:
                self.notebook.select(page)
            self._sync_workspace_nav()

        def _sync_workspace_nav(self):
            selected = self.notebook.select()
            for page, button in self.workspace_nav_buttons.items():
                button.style = "primary" if selected == str(page) else "ghost"
                button._draw()

        def _workspace_tab_changed(self, _event=None):
            self._sync_workspace_nav()
            try:
                active_page = self.nametowidget(self.notebook.select())
            except (KeyError, tk.TclError):
                return
            if active_page is self.projects_page:
                self._show_projects(select=False)
            elif active_page is self.clips_page and self._clips_show_deleted_project():
                self._show_clip_welcome()
            elif active_page is self.setup_page:
                self.setup_view.shown()

        def _build_setup_page(self):
            """The Setup tab (2.9.53): services, keys and the health check.
            Everything about it lives in setup_page.py."""

            def show_dialog(d):
                d.update_idletasks()
                x = self.winfo_rootx() + (self.winfo_width() - d.winfo_reqwidth()) // 2
                y = self.winfo_rooty() + (self.winfo_height() - d.winfo_reqheight()) // 2
                d.geometry(f"+{max(x, 0)}+{max(y, 0)}")
                d.deiconify()
                dark_titlebar(d, SURF)
                d.grab_set()

            def busy():
                editors = getattr(self, "clip_editors", {}).values()
                return bool(
                    self.app_busy
                    or self._busy()
                    or self.whisper_jobs
                    or self.background_requests
                    or any(session["process"].poll() is None for session in editors)
                )

            self.setup_view = SetupPage(
                self,
                self.setup_page,
                SimpleNamespace(
                    tk=tk,
                    ttk=ttk,
                    messagebox=messagebox,
                    px=px,
                    Btn=Btn,
                    Chip=Chip,
                    card=card,
                    section_header=section_header,
                    show_dialog=show_dialog,
                    alert=self._alert,
                    SANS=SANS,
                    SEMI=SEMI,
                    BG=BG,
                    SURF=SURF,
                    SURF2=SURF2,
                    BORDER=BORDER,
                    LINE=T["line"],
                    FG=FG,
                    MUTED=MUTED,
                    DIM=DIM,
                    ACCENT_H=ACCENT_H,
                    OK=OK,
                    WARN=WARN,
                    ERR=ERR,
                ),
                SimpleNamespace(
                    busy=busy,
                    update=self._update_components,
                    repair=self._repair_app,
                    call=lambda fn: self.q.put(("ui_call", fn)),
                ),
            )

        def _spending_ok(self):
            """Ask before a paid request once this month's estimate has reached
            the user's limit (Setup, Spending). One yes lasts until the limit or
            the month changes, or the app is closed."""
            over = spending.over_limit()
            if not over:
                return True
            asked = (time.strftime("%Y-%m"), over[1])
            if asked == self.spending_accepted:
                return True
            if not messagebox.askyesno(
                APP_NAME,
                f"This month's paid requests have cost about ${over[0]:.2f}. You asked to be "
                f"warned at ${over[1]:.2f}.\n\nContinue anyway?",
                icon="warning",
            ):
                self.status.set("Nothing was sent. The spending limit is under Setup.")
                return False
            self.spending_accepted = asked
            return True

        def _backup_level(self, job_id, error):
            """After a failed ChatGPT request: the level the user agrees to try
            instead, or "". Never tried without asking: it is a new, paid request."""
            other = jobs.other_level(job_id)
            if (
                not isinstance(error, ChatGPTError)
                or not error.another_model_may_help
                or jobs.backup(job_id) != "ask"
                or not other
            ):
                return ""
            if not messagebox.askyesno(
                APP_NAME,
                f"{error}\n\nTry once more with {jobs.LABELS[other]} instead of "
                f"{jobs.LABELS[jobs.level(job_id)]}? This is a new request and usually costs "
                f"{jobs.money(jobs.usual_usd(job_id, other))}.",
            ):
                return ""
            return other

        def _start_request(self, work):
            """Run ``work`` on a thread, counted so that a repair (which closes
            the app) never cuts off a request that may already be paid for."""
            with self.whisper_lock:
                self.background_requests += 1

            def run():
                try:
                    work()
                finally:
                    with self.whisper_lock:
                        self.background_requests -= 1

            threading.Thread(target=run, daemon=True).start()

        def _repair_app(self):
            """Close the app and run its installer, which opens the app again."""
            subprocess.Popen(
                ["cmd.exe", "/c", str(PROJECT_DIR / "Install.bat")],
                cwd=str(PROJECT_DIR),
                creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
            )
            self._close()

        # ---------- small helpers ----------
        def _initial_status(self):
            return (
                "Ready. Paste a YouTube link and press Transcribe."
                if model_ready()
                else "Ready. The speech model (about 1.7 GB) downloads once on first use."
            )

        def _model_chip(self):
            if model_ready():
                self.chip_model.set("Speech model ready", OK)
            else:
                self.chip_model.set("Model downloads on first run", WARN)

        def _refresh_empty(self):
            if self.text.get("1.0", "end-1c").strip():
                self.empty.place_forget()
            else:
                self.empty.place(relx=0.5, rely=0.5, anchor="center")

        def _set_busy(self, busy):
            self.app_busy = bool(busy)
            self.start_btn.set_state(not busy)
            self.cancel_btn.set_state(busy)

        def _random_caption_styles_toggled(self):
            enabled = bool(self.random_caption_styles.get())
            save_settings(random_caption_styles=enabled)
            self.status.set(
                "Random caption styles are on: each new clip gets its own readable color, "
                "font, and effects."
                if enabled
                else "Random caption styles are off: new clips use the classic white captions."
            )

        def _toggle_clip_options(self):
            # The clip options only matter when clips are made; grey them out
            # otherwise (their checked state is kept).
            state = "normal" if self.make_clips.get() else "disabled"
            for check in (self.longer_check, self.random_styles_check):
                check.configure(state=state, cursor="hand2" if state == "normal" else "arrow")

        def _show_clips(self, result, select=True):
            self.clip_job_view = None
            self.clip_post_views = {}
            for item in result.get("clips", []):
                item["post_text"] = clean_post_text(item.get("post_text", ""))
                item["post_text_error"] = str(item.get("post_text_error") or "").strip()
            project_dir = Path(result.get("project_dir", ""))
            manifest_path = project_dir / "project.json"
            if project_dir.exists() and manifest_path.exists():
                # Tidy the saved copy in place. Never copy post text from
                # ``result`` into the file: it can be older than what the
                # background job saved, and would erase it for every clip.
                try:
                    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                    changed = False
                    for item in manifest.get("clips", []):
                        cleaned = clean_post_text(item.get("post_text", ""))
                        if cleaned != item.get("post_text", ""):
                            item["post_text"] = cleaned
                            changed = True
                    if changed:
                        write_json_atomic(manifest_path, manifest)
                except Exception:
                    pass
            for child in self.clips_page.winfo_children():
                child.destroy()
            win = tk.Frame(self.clips_page, bg=BG)
            win.pack(fill="both", expand=True)
            self.clips_view = win
            has_project = bool(result.get("project_dir")) and manifest_path.exists()
            self.clips_project_dir = str(project_dir) if result.get("project_dir") else None
            if select:
                self.notebook.select(self.clips_page)
            self.notebook.tab(
                self.clips_page, text=f"  {STUDIO_NAME} · {len(result.get('clips', []))}  "
            )
            project_manifest = {}
            if has_project:
                try:
                    project_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    project_manifest = {}

            clip_count = len(result.get("clips", []))
            project_title = str(project_manifest.get("title") or "")
            head, title_row = section_header(
                win,
                STUDIO_BREADCRUMB,
                "Your clips" if clip_count else "Transcript",
                (project_title + "  ·  " if project_title else "")
                + (
                    "Vertical videos with captions, best first"
                    if clip_count
                    else "Transcript · no clips yet"
                ),
                f"{clip_count:02d}",
            )
            if project_dir.exists():
                tk.Button(
                    head,
                    text="Delete project",
                    command=lambda p=project_dir, w=win: self._delete_project(p, w),
                    bg=BG,
                    fg=T["danger_fg"],
                    activebackground=T["danger_bg_active"],
                    activeforeground=T["danger_fg_active"],
                    relief="flat",
                    bd=0,
                    highlightthickness=1,
                    highlightbackground=T["danger_border"],
                    padx=px(14),
                    pady=px(9),
                    cursor="hand2",
                    font=(SEMI, 9),
                ).pack(side="right")
            if has_project and clip_count:
                # Projects without clips get "Create clips" in the panel below.
                Btn(
                    head,
                    # Keeps every clip and adds new ones (2.9.5), so it is no
                    # longer a "Redo".
                    "Find more clips",
                    lambda p=project_dir: self._start_clip_job(p, redo=True),
                    "secondary",
                    height=36,
                    parent_bg=BG,
                ).pack(side="right", padx=(0, px(8)))
            transcript_button = self._transcript_menu_button(head, project_dir)
            if transcript_button is not None:
                transcript_button.pack(side="right", padx=(0, px(8)))
            # Jump to another project's clips or transcript without the
            # Projects page (2.9.11).
            self._close_project_switcher()
            self._project_switcher_button(head, str(project_dir) if has_project else "").pack(
                side="right", padx=(0, px(8))
            )
            self._finish_studio_header(title_row, project_title)
            divider = tk.Frame(win, bg=T["line"], height=1)
            divider.pack(fill="x")
            gallery_meta = tk.Frame(win, bg=BG)
            gallery_meta.pack(fill="x", padx=px(26), pady=(px(14), px(10)))
            for text in (
                ("INSTAGRAM REELS", "9:16 FORMAT", "RANKED BY AI SCORE") if clip_count else ()
            ):
                tk.Label(
                    gallery_meta,
                    text=text,
                    bg=SURF2,
                    fg=MUTED if text != "INSTAGRAM REELS" else T["highlight_fg"],
                    font=(SEMI, 8),
                    padx=px(9),
                    pady=px(5),
                ).pack(side="left", padx=(0, px(7)))
            self.clip_notice = tk.StringVar(
                value=(
                    "Preparing social post copy in background…"
                    if result.get("post_copy_pending")
                    else ""
                )
            )
            tk.Label(
                gallery_meta,
                textvariable=self.clip_notice,
                bg=BG,
                fg=ACCENT_H,
                font=(SEMI, 9),
            ).pack(side="right")
            cover_status = tk.Label(
                win,
                text="Preparing reel covers…",
                bg=SURF2,
                fg=MUTED,
                font=(SANS, 9),
                anchor="w",
            )
            cover_status.pack(fill="x", padx=px(26), pady=(0, px(4)))
            cover_status.pack_forget()
            cover_progress = ttk.Progressbar(
                win, mode="determinate", maximum=100, style="Dark.Horizontal.TProgressbar"
            )
            change_tasks = {}
            spinner_active = [False]

            def refresh_change_progress():
                if not win.winfo_exists():
                    return
                active = list(change_tasks.values())
                if not active:
                    cover_progress.stop()
                    spinner_active[0] = False
                    cover_progress.configure(mode="determinate", value=0)
                    cover_progress.pack_forget()
                    return
                if not cover_status.winfo_manager():
                    cover_status.pack(fill="x", padx=px(26), pady=(0, px(4)), before=body)
                if not cover_progress.winfo_manager():
                    cover_progress.pack(fill="x", padx=px(26), pady=(0, px(10)), before=body)
                cover_status.configure(text=active[-1]["detail"])
                if any(task["mode"] == "indeterminate" for task in active):
                    if not spinner_active[0]:
                        cover_progress.stop()
                        cover_progress.configure(mode="indeterminate")
                        cover_progress.start(12)
                        spinner_active[0] = True
                else:
                    if spinner_active[0] or cover_progress.cget("mode") != "determinate":
                        cover_progress.stop()
                        cover_progress.configure(mode="determinate")
                        spinner_active[0] = False
                    values = [task["value"] for task in active]
                    cover_progress.configure(value=sum(values) / len(values))

            def start_change(task_id, mode, value, detail):
                change_tasks[task_id] = {"mode": mode, "value": value, "detail": detail}
                refresh_change_progress()

            def update_change(task_id, detail, value=None):
                task = change_tasks.get(task_id)
                if task is None:
                    return
                task["detail"] = detail
                if value is not None:
                    task["value"] = max(0, min(100, value))
                refresh_change_progress()

            def finish_change(task_id, detail=None, keep_status=False):
                change_tasks.pop(task_id, None)
                if change_tasks:
                    refresh_change_progress()
                    return
                cover_progress.stop()
                spinner_active[0] = False
                cover_progress.configure(mode="determinate", value=0)
                cover_progress.pack_forget()
                if keep_status and detail:
                    cover_status.configure(text=detail)
                    if not cover_status.winfo_manager():
                        cover_status.pack(fill="x", padx=px(26), pady=(0, px(4)), before=body)
                else:
                    cover_status.pack_forget()

            change_activity = {
                "start": start_change,
                "update": update_change,
                "finish": finish_change,
            }
            if result.get("errors"):
                warning = tk.Frame(
                    win,
                    bg=T["notice_bg"],
                    highlightthickness=1,
                    highlightbackground=T["notice_border"],
                )
                warning.pack(fill="x", padx=px(26), pady=(0, px(10)))
                tk.Label(
                    warning,
                    text=(
                        "Some clips could not be made: "
                        if result.get("clips")
                        else "Clips could not be created: "
                    )
                    + "  ·  ".join(result["errors"]),
                    bg=T["notice_bg"],
                    fg=T["notice_fg"],
                    font=(SANS, 9),
                    wraplength=px(1100),
                    justify="left",
                    anchor="w",
                ).pack(fill="x", padx=px(12), pady=px(10))
            if not result.get("clips"):
                cover_status.pack_forget()
                cover_progress.pack_forget()
                empty_state = tk.Frame(
                    win,
                    bg=SURF,
                    highlightthickness=1,
                    highlightbackground=T["line"],
                )
                empty_state.pack(fill="both", expand=True, padx=px(26), pady=(px(8), px(26)))
                if not has_project:
                    tk.Label(
                        empty_state,
                        text="No clips were created",
                        bg=SURF,
                        fg=FG,
                        font=(SEMI, 17),
                    ).pack(anchor="w", padx=px(24), pady=(px(26), px(7)))
                    tk.Label(
                        empty_state,
                        text="There are no reels to review for this run.",
                        bg=SURF,
                        fg=MUTED,
                        font=(SANS, 10),
                        wraplength=px(760),
                        justify="left",
                    ).pack(anchor="w", padx=px(24))
                    return
                audio_only = project_source_kind(project_manifest) == AUDIO_SOURCE
                intro = tk.Frame(empty_state, bg=SURF)
                intro.pack(fill="x", padx=px(24), pady=(px(20), px(12)))
                Btn(
                    intro,
                    "Create clips",
                    lambda p=project_dir: self._start_clip_job(p, redo=False),
                    "primary",
                    height=38,
                    parent_bg=SURF,
                ).pack(side="right", anchor="n", padx=(px(16), 0))
                tk.Label(
                    intro,
                    text="No clips yet" if not result.get("errors") else "No clips were created",
                    bg=SURF,
                    fg=FG,
                    font=(SEMI, 15),
                    anchor="w",
                ).pack(fill="x")
                tk.Label(
                    intro,
                    text=(
                        "Create clips finds the best moments in this talk and makes vertical "
                        "clips with captions. The talk is not transcribed again."
                        + (
                            " This project was transcribed without clips, so the video is "
                            "downloaded from YouTube first."
                            if audio_only
                            else ""
                        )
                    ),
                    bg=SURF,
                    fg=MUTED,
                    font=(SANS, 10),
                    wraplength=px(760),
                    justify="left",
                    anchor="w",
                ).pack(fill="x", pady=(px(4), 0))
                transcript_files = dict(
                    (label, path) for label, path in project_transcript_files(project_dir)
                )
                transcript_path = transcript_files.get("Transcript")
                if transcript_path is not None:
                    tk.Label(
                        empty_state,
                        text="TRANSCRIPT",
                        bg=SURF,
                        fg=ACCENT_H,
                        font=(SEMI, 8),
                        anchor="w",
                    ).pack(fill="x", padx=px(24), pady=(px(6), px(4)))
                    viewer_frame = tk.Frame(empty_state, bg=SURF)
                    viewer_frame.pack(fill="both", expand=True, padx=px(24), pady=(0, px(20)))
                    viewer = tk.Text(
                        viewer_frame,
                        bg=SURF2,
                        fg=FG,
                        relief="flat",
                        wrap="word",
                        font=(SANS, 10),
                        padx=px(12),
                        pady=px(10),
                        highlightthickness=0,
                    )
                    viewer_scroll = ttk.Scrollbar(
                        viewer_frame,
                        orient="vertical",
                        command=viewer.yview,
                        style="Dark.Vertical.TScrollbar",
                    )
                    viewer.configure(yscrollcommand=viewer_scroll.set)
                    viewer_scroll.pack(side="right", fill="y")
                    viewer.pack(side="left", fill="both", expand=True)
                    try:
                        viewer.insert(
                            "1.0",
                            transcript_path.read_text(encoding="utf-8", errors="replace"),
                        )
                    except OSError as exc:
                        viewer.insert("1.0", f"Could not read the transcript: {exc}")
                    viewer.configure(state="disabled")
                return

            body = tk.Frame(win, bg=BG)
            body.pack(fill="both", expand=True, padx=px(18), pady=(0, px(18)))
            self.clip_body = body
            canvas = tk.Canvas(body, bg=BG, highlightthickness=0, yscrollincrement=px(24))
            scrollbar = ttk.Scrollbar(
                body, orient="vertical", command=canvas.yview, style="Dark.Vertical.TScrollbar"
            )
            grid = tk.Frame(canvas, bg=BG)
            # Keep the card rows pinned to the top when the gallery has only
            # one short row of clips.
            grid.grid_anchor("nw")
            canvas_window = canvas.create_window((0, 0), window=grid, anchor="nw")
            canvas.configure(yscrollcommand=scrollbar.set)
            canvas.pack(side="left", fill="both", expand=True)
            scrollbar.pack(side="right", fill="y")

            def sync_gallery_canvas(_event=None):
                try:
                    if not canvas.winfo_exists():
                        return
                    was_at_top = canvas.yview()[0] <= 0.000001
                    canvas_width = max(1, canvas.winfo_width())
                    current_width = int(float(canvas.itemcget(canvas_window, "width") or 0))
                    if current_width != canvas_width:
                        # Set the width so cards can reflow, but leave the
                        # canvas window's height content-driven. Forcing a
                        # measured height here can leave a stale tall window
                        # after the gallery reflows from one column to two.
                        canvas.itemconfigure(canvas_window, width=canvas_width)
                    canvas.coords(canvas_window, 0, 0)
                    grid.update_idletasks()
                    content_height = max(1, grid.winfo_reqheight())
                    canvas.configure(scrollregion=(0, 0, canvas_width, content_height))
                    if was_at_top:
                        canvas.yview_moveto(0.0)
                except (tk.TclError, ValueError):
                    return

            grid.bind("<Configure>", lambda _e: canvas.after_idle(sync_gallery_canvas), add="+")
            canvas.bind("<Configure>", lambda _e: canvas.after_idle(sync_gallery_canvas), add="+")

            card_entries = []
            for index, clip in enumerate(result["clips"]):
                outer = tk.Frame(
                    grid,
                    bg=SURF,
                    highlightbackground=T["line"],
                    highlightthickness=1,
                    width=px(470),
                )
                tk.Frame(outer, bg=ACCENT, height=px(2)).pack(fill="x")
                top = tk.Frame(outer, bg=SURF)
                top.pack(fill="x", padx=px(14), pady=(px(11), px(9)))
                tk.Label(
                    top,
                    text="INSTAGRAM REEL",
                    bg=T["score_bg"],
                    fg=T["highlight_fg"],
                    font=(SEMI, 8),
                    padx=px(9),
                    pady=px(5),
                ).pack(side="left")
                metrics = tk.Frame(top, bg=SURF)
                metrics.pack(side="right")
                if clip.get("score") is not None:
                    tk.Label(
                        metrics,
                        text=f"AI SCORE  {int(clip['score'])}%",
                        bg=T["tag_bg"],
                        fg=T["tag_fg"],
                        font=(SEMI, 8),
                        padx=px(8),
                        pady=px(5),
                    ).pack(side="right", padx=(px(6), 0))
                tk.Label(
                    metrics,
                    text=f"{int(clip['duration'])} SEC",
                    bg=SURF2,
                    fg=MUTED,
                    font=(SEMI, 8),
                    padx=px(8),
                    pady=px(5),
                ).pack(side="right")
                if clip.get("needs_review"):
                    # Borderline score, or the content check was unsure whether
                    # the clip keeps the speaker's meaning, a ruling's conditions
                    # or a sensitive topic's framing: check it before posting.
                    tk.Label(
                        metrics,
                        text="NEEDS REVIEW",
                        bg=SURF2,
                        fg=WARN,
                        font=(SEMI, 8),
                        padx=px(8),
                        pady=px(5),
                    ).pack(side="right", padx=(0, px(6)))
                    tk.Label(
                        outer,
                        text="Check before posting: "
                        + "; ".join(str(r) for r in clip.get("review_reasons") or [])[:300],
                        bg=SURF,
                        fg=WARN,
                        font=(SANS, 9),
                        wraplength=px(440),
                        justify="left",
                        anchor="w",
                    ).pack(fill="x", padx=px(14), pady=(0, px(8)))

                main_content = tk.Frame(outer, bg=SURF)
                main_content.pack(fill="both", expand=True, padx=px(14), pady=(0, px(14)))
                poster_box = tk.Frame(
                    main_content, bg=T["poster_bg"], width=px(152), height=px(270)
                )
                poster_box.pack_propagate(False)
                poster_box.pack(side="left", anchor="n")
                try:
                    from PIL import Image, ImageOps, ImageTk

                    with Image.open(clip["poster"]) as opened:
                        preview = ImageOps.fit(
                            opened.convert("RGB"),
                            (px(152), px(270)),
                            method=Image.Resampling.LANCZOS,
                            centering=(0.5, 0.5),
                        )
                    photo = ImageTk.PhotoImage(preview)
                    poster_box.image = photo
                    tk.Label(
                        poster_box, image=photo, bg=SURF, borderwidth=0, highlightthickness=0
                    ).pack(fill="both", expand=True)
                except Exception:
                    tk.Label(
                        poster_box, text="9:16 preview", bg=T["poster_bg"], fg=MUTED, font=(SANS, 9)
                    ).pack(expand=True)
                self._load_reel_cover_thumbnail(clip, poster_box)

                details = tk.Frame(main_content, bg=SURF)
                details.pack(side="left", fill="both", expand=True, padx=(px(14), 0))
                # No clip title here: the Community Post panel gets the space.
                # Every card's panel has the same fixed height; a post that
                # does not fit is shortened (see ``_set_card_post``).
                post_panel = tk.Frame(
                    details,
                    bg=SURF2,
                    highlightbackground=T["card_border"],
                    highlightthickness=1,
                    height=px(CARD_POST_PANEL_HEIGHT),
                )
                post_panel.pack_propagate(False)
                post_panel.pack(fill="x")
                tk.Label(
                    post_panel,
                    text="COMMUNITY POST",
                    bg=SURF2,
                    fg=ACCENT_H,
                    font=(SEMI, 8),
                    anchor="w",
                ).pack(fill="x", padx=px(10), pady=(px(8), px(3)))
                post_label = tk.Label(
                    post_panel,
                    bg=SURF2,
                    font=(SANS, 10),
                    wraplength=px(245),
                    justify="left",
                    anchor="nw",
                )
                post_label.pack(fill="x", padx=px(10), pady=(0, px(9)))
                self._set_card_post(
                    post_label,
                    card_post_preview(clip["post_text"])
                    or (
                        post_error_message(clip["post_text_error"])
                        if clip["post_text_error"]
                        else EMPTY_POST_HINT
                    ),
                    WARN
                    if clip["post_text_error"] and not clip["post_text"]
                    else (FG if clip["post_text"] else MUTED),
                    full_text=clean_post_text(clip["post_text"]) or None,
                )

                tk.Frame(details, bg=T["line"], height=1).pack(fill="x", pady=(px(10), px(7)))
                actions = tk.Frame(details, bg=SURF)
                actions.pack(fill="x")
                action_buttons = []

                def add_action(icon, label, tooltip, command, accent=ACCENT):
                    action = IconAction(
                        actions, icon, label, tooltip, command, accent, parent_bg=SURF
                    )
                    action_buttons.append(action)
                    return action

                # Bind this card's frame and buttons now: a plain closure would
                # see the loop's last card and re-lay out only its buttons.
                def layout_actions(columns, actions=actions, action_buttons=action_buttons):
                    for column in range(4):
                        actions.columnconfigure(column, weight=1 if column < columns else 0)
                    for action_index, action in enumerate(action_buttons):
                        action.grid(
                            row=action_index // columns,
                            column=action_index % columns,
                            sticky="ew",
                            padx=px(3),
                            pady=px(3),
                        )

                # Four buttons for the way a clip is finished; the rest is in the
                # "More" menu (2.9.55).
                add_action(
                    "preview",
                    "Edit",
                    "Watch, trim and edit captions in one window",
                    lambda c=clip, w=win: self._open_clip_editor(c, w),
                    "#70D4E5",
                )
                # Cover and post text in one click, for a clip the user has
                # decided to publish (2.9.7). Asks for optional cover text once.
                prepare_button = add_action(
                    "post",
                    "Prepare post",
                    "Make this clip's cover and post text together",
                    lambda: None,
                    "#6EE7B7",
                )
                publish_button = add_action(
                    "publish",
                    "Publish",
                    "Published to Instagram · publish again"
                    if clip.get("instagram_permalink") or clip.get("instagram_media_id")
                    else "Publish to Instagram as a Reel",
                    lambda: None,
                    "#F9A8D4",
                )
                publish_button.set_command(
                    lambda c=clip, b=publish_button, w=win, a=change_activity: self._publish_clip(
                        c, b, w, a
                    )
                )
                more_button = add_action(
                    "edit",
                    "More  ▾",
                    "Cover, post text, transcript, folder and delete",
                    lambda: None,
                    "#FCD38A",
                )

                cover_button = MenuAction("Make cover only…")
                cover_button.set_command(
                    lambda c=clip, box=poster_box, s=cover_status, p=cover_progress, w=win, a=change_activity, b=cover_button: (
                        self._ask_cover_text_and_regenerate(c, box, (b,), s, p, w, a)
                    )
                )
                cover_actions = (cover_button,)
                write_post_button = MenuAction("Write post text with ChatGPT")
                edit_post_button = MenuAction("Edit post text")
                copy_post_button = MenuAction(
                    "Copy post text", lambda c=clip, w=win: self._copy_clip_text(c, w)
                )
                copy_post_button.set_state(bool(clip["post_text"]))
                self.clip_post_views[str(clip.get("path") or "")] = (
                    clip,
                    post_label,
                    copy_post_button,
                )
                write_post_button.set_command(
                    lambda c=clip, label=post_label, w=win, a=change_activity, b=write_post_button, cb=copy_post_button: (
                        self._regenerate_clip_post_text(c, label, b, w, cb, a)
                    )
                )
                edit_post_button.set_command(
                    lambda c=clip, label=post_label, w=win, cb=copy_post_button, frame=post_panel: (
                        self._edit_clip_post_text(c, label, w, cb, frame)
                    )
                )
                prepare_button.set_command(
                    lambda c=clip, box=poster_box, s=cover_status, p=cover_progress, w=win, a=change_activity, cb_=cover_button, pb=prepare_button, label=post_label, rb=write_post_button, cpb=copy_post_button: (
                        self._ask_cover_text_and_regenerate(
                            c,
                            box,
                            (cb_, pb),
                            s,
                            p,
                            w,
                            a,
                            also_post=lambda: self._regenerate_clip_post_text(
                                c, label, rb, w, cpb, a
                            ),
                        )
                    )
                )
                more_actions = (
                    copy_post_button,
                    edit_post_button,
                    write_post_button,
                    None,
                    cover_button,
                    MenuAction(
                        "Save cover image", lambda c=clip, w=win: self._export_clip_cover(c, w)
                    ),
                    None,
                    MenuAction("Open transcript", lambda c=clip: self._open_clip_transcript(c)),
                    MenuAction("Show clip in folder", lambda c=clip: self._download_clip(c)),
                    None,
                    MenuAction("Delete clip…", lambda c=clip, w=win: self._delete_clip(c, w)),
                )
                more_button.set_command(
                    lambda b=more_button, actions=more_actions: self._popup_menu(
                        b, [action and action.item() for action in actions]
                    )
                )
                layout_actions(2)
                card_entries.append(
                    (
                        outer,
                        post_label,
                        clip,
                        poster_box,
                        cover_actions,
                        actions,
                        action_buttons,
                        layout_actions,
                    )
                )

            def relayout_clip_cards(_event=None):
                available_width = max(px(320), canvas.winfo_width())
                min_card_width = px(430)
                gutter = px(10)
                columns = max(
                    1,
                    min(
                        3,
                        len(card_entries),
                        (available_width + gutter) // (min_card_width + gutter),
                    ),
                )
                card_width = max(min_card_width, (available_width - columns * gutter) // columns)
                side_margin = None
                if columns == 1:
                    # Small windows: cap the single card's width and center it
                    # instead of leaving it pinned to the left edge.
                    max_single_width = px(820)
                    card_width = min(
                        max(min_card_width, available_width - 2 * gutter), max_single_width
                    )
                    side_margin = max(0, (available_width - card_width) // 2)
                # Reset every column's weight so a stale weight from a wider
                # layout (e.g. 2 columns -> 1) cannot steal space and push the
                # remaining column off-center.
                # Used columns share one uniform group so every card gets the
                # same width, whatever each card's content asks for.
                for column_index in range(3):
                    in_use = column_index < columns
                    grid.columnconfigure(
                        column_index,
                        weight=1 if in_use else 0,
                        uniform="clip_cards" if in_use else "",
                    )
                for card_index, (
                    card,
                    post_label,
                    _clip,
                    _poster,
                    _cover_actions,
                    _actions,
                    action_buttons,
                    layout_actions,
                ) in enumerate(card_entries):
                    row, col = divmod(card_index, columns)
                    detail_width = card_width - px(152 + 14 + 28)
                    widest = max(button.requested_width for button in action_buttons)
                    action_columns = 4 if detail_width >= 4 * (widest + px(6)) else 2
                    card.configure(width=card_width)
                    card_padx = (
                        (side_margin, side_margin) if side_margin is not None else (0, gutter)
                    )
                    card.grid(row=row, column=col, sticky="nsew", padx=card_padx, pady=px(8))
                    layout_actions(action_columns)
                    # Panel padding (2 x 10) plus border and a little slack, so
                    # wrapped lines never run past the panel's right edge.
                    post_label.configure(wraplength=max(px(175), detail_width - px(28)))
                    self._fit_card_post(post_label)

            canvas.bind("<Configure>", relayout_clip_cards, add="+")

            # Route wheel and precision-touchpad gestures from every gallery
            # child (including cards and buttons) into the clips canvas.
            wheel_fraction = [0.0]
            wheel_tag = f"ClipGalleryWheel{id(win)}"

            def scroll_gallery_units(units):
                if not units:
                    return
                if units < 0 and canvas.yview()[0] <= 0.000001:
                    # Keep upward wheel gestures from exposing space above row 1.
                    canvas.yview_moveto(0.0)
                    return
                canvas.yview_scroll(units, "units")

            def scroll_gallery(event):
                button_number = getattr(event, "num", None)
                if button_number == 4:
                    scroll_gallery_units(-3)
                elif button_number == 5:
                    scroll_gallery_units(3)
                else:
                    delta = getattr(event, "delta", 0)
                    if delta:
                        wheel_fraction[0] += -delta / 40.0
                        units = int(wheel_fraction[0])
                        if units:
                            wheel_fraction[0] -= units
                            scroll_gallery_units(units)
                return "break"

            win.bind_class(wheel_tag, "<MouseWheel>", scroll_gallery)
            win.bind_class(wheel_tag, "<Button-4>", scroll_gallery)
            win.bind_class(wheel_tag, "<Button-5>", scroll_gallery)

            def attach_gallery_wheel(widget):
                tags = widget.bindtags()
                if wheel_tag not in tags:
                    widget.bindtags((wheel_tag,) + tags)
                for child in widget.winfo_children():
                    attach_gallery_wheel(child)

            attach_gallery_wheel(body)

            def initialize_clip_gallery_view():
                try:
                    if not canvas.winfo_exists():
                        return
                    relayout_clip_cards()
                    sync_gallery_canvas()

                    def show_first_clip_row():
                        if canvas.winfo_exists():
                            canvas.yview_moveto(0.0)

                    # Width changes and wrapped labels can queue another
                    # canvas sync. Put the initial view at row one after those
                    # idle geometry updates have completed.
                    canvas.after_idle(lambda: canvas.after(1, show_first_clip_row))
                except tk.TclError:
                    return

            # Tk can configure the canvas before the clip cards are created.
            # Reflow after the first geometry pass so the gallery opens at row 1.
            canvas.after(80, initialize_clip_gallery_view)
            # Covers are no longer created when the gallery opens (2.9.6): a
            # clip shows its video frame until "Cover" is pressed on it.

        def _update_clip_posts(self, result):
            updated = 0
            for item in result.get("clips", []):
                path = str(item.get("path") or "")
                view = getattr(self, "clip_post_views", {}).get(path)
                if not view:
                    continue
                clip, post_label, copy_button = view
                clip["post_text"] = clean_post_text(item.get("post_text", ""))
                clip["post_text_error"] = str(item.get("post_text_error") or "").strip()
                text = card_post_preview(clip["post_text"])
                if not text and clip["post_text_error"]:
                    text = post_error_message(clip["post_text_error"])
                if post_label.winfo_exists():
                    self._set_card_post(
                        post_label,
                        text,
                        WARN if clip["post_text_error"] and not clip["post_text"] else FG,
                        full_text=clip["post_text"] or None,
                    )
                copy_button.set_state(bool(clip["post_text"]))
                updated += 1
            if updated:
                self.clip_notice.set("")
                self.status.set("Social post copy is ready and saved to the project.")

        def _regenerate_clip_post_text(
            self,
            clip,
            post_label,
            action_button,
            parent,
            copy_button,
            change_activity,
            level="",
        ):
            if not self._spending_ok():
                return
            action_button.set_state(False)
            self.status.set("ChatGPT is writing the post text…")
            activity_id = object()
            change_activity["start"](
                activity_id,
                "indeterminate",
                0,
                f"Writing post text for {Path(clip['path']).name}…",
            )
            updates = queue.Queue()

            def worker():
                try:
                    from .clip_engine import _post_text, read_srt

                    entries = read_srt(Path(clip["srt"]))
                    transcript = " ".join(item["text"] for item in entries)
                    project_dir = Path(clip.get("project_dir") or Path(clip["path"]).parent)
                    try:
                        project = json.loads(
                            (project_dir / "project.json").read_text(encoding="utf-8")
                        )
                    except (OSError, ValueError):
                        project = {}
                    with jobs.trying("posts", level or jobs.level("posts")):
                        _hook, post_text = _post_text(
                            transcript,
                            clip.get("language", project.get("language", "en")),
                            video_title=project.get("title", ""),
                            # The clip's lesson describes it; the score reason
                            # names its weakness, which is no context for a post.
                            clip_context=clip.get("semantic_summary")
                            or clip.get("score_reason", ""),
                            progress_cb=lambda _stage, _percent, detail: updates.put(
                                ("progress", detail)
                            ),
                        )
                    saved = save_clip_post_text(project_dir, clip["path"], post_text)
                    updates.put(("done", saved))
                except Exception as exc:
                    updates.put(("error", exc))

            def poll():
                if not parent.winfo_exists():
                    return
                try:
                    while True:
                        item = updates.get_nowait()
                        if item[0] == "progress":
                            change_activity["update"](activity_id, f"Writing post text · {item[1]}")
                        elif item[0] == "done":
                            saved = item[1]
                            clip["post_text"] = saved
                            clip["post_text_error"] = ""
                            action_button.set_state(True)
                            self._set_card_post(
                                post_label, card_post_preview(saved), FG, full_text=saved
                            )
                            if copy_button is not None:
                                copy_button.set_state(True)
                            self.status.set("Post text written and saved.")
                            change_activity["finish"](
                                activity_id, f"Post text written for {Path(clip['path']).name}."
                            )
                            return
                        elif item[0] == "error":
                            action_button.set_state(True)
                            error = item[1]
                            self.status.set(f"Post text could not be written: {error}")
                            change_activity["finish"](
                                activity_id,
                                f"Post text generation failed for {Path(clip['path']).name}.",
                            )
                            other = "" if level else self._backup_level("posts", error)
                            if other and parent.winfo_exists():
                                self._regenerate_clip_post_text(
                                    clip,
                                    post_label,
                                    action_button,
                                    parent,
                                    copy_button,
                                    change_activity,
                                    other,
                                )
                            return
                except queue.Empty:
                    pass
                if parent.winfo_exists():
                    parent.after(100, poll)

            self._start_request(worker)
            parent.after(100, poll)

        def _publish_clip(self, clip, action_button, parent, change_activity):
            """Publish one clip to Instagram as a Reel, after the user confirms."""
            from . import instagram

            name = Path(clip["path"]).name
            if not instagram.is_configured():
                if messagebox.askyesno(
                    APP_NAME,
                    "Instagram is not connected yet.\n\nThe first time takes about 10 minutes "
                    "and needs an Instagram Business or Creator account.\n\nOpen Setup now?",
                ):
                    self._select_workspace(self.setup_page)
                return
            caption = clean_post_text(clip.get("post_text", ""))
            try:
                caption = instagram.check_caption(caption)
            except instagram.InstagramError as exc:
                self._alert(str(exc))
                return
            preview = post_text_preview(caption) if caption else "(no post text)"
            already = clip.get("instagram_permalink") or clip.get("instagram_media_id")
            question = (
                (
                    "This clip was already published to Instagram. Publish it again?\n\n"
                    if already
                    else ""
                )
                + f"Publish {name} to Instagram as a Reel now? It will be public "
                "immediately and can only be removed in the Instagram app.\n\n"
                f"Post text:\n{preview}"
            )
            if not caption:
                question += "\n\nThis clip has no post text; it will be posted without a caption."
            if not messagebox.askyesno(APP_NAME, question, icon="warning"):
                return

            action_button.set_state(False)
            self.status.set(f"Publishing {name} to Instagram…")
            activity_id = object()
            change_activity["start"](
                activity_id, "determinate", 0, f"Publishing {name} to Instagram…"
            )
            updates = queue.Queue()

            def worker():
                try:
                    result = instagram.publish_reel(
                        clip["path"],
                        caption,
                        progress_cb=lambda percent, detail: updates.put(
                            ("progress", percent, detail)
                        ),
                    )
                    published = {
                        "instagram_media_id": result["media_id"],
                        "instagram_permalink": result["permalink"],
                        "instagram_username": result["username"],
                        "instagram_published_at": datetime.now().isoformat(timespec="seconds"),
                    }
                    try:
                        project_dir = clip.get("project_dir") or Path(clip["path"]).parent
                        update_saved_clip(project_dir, clip["path"], published)
                    except (OSError, ValueError):
                        pass  # published; only the record could not be saved
                    updates.put(("done", published))
                except Exception as exc:
                    updates.put(("error", str(exc)))

            def poll():
                if not parent.winfo_exists():
                    return
                try:
                    while True:
                        item = updates.get_nowait()
                        if item[0] == "progress":
                            _, percent, detail = item
                            change_activity["update"](
                                activity_id, f"Instagram · {name} · {detail}", percent
                            )
                        elif item[0] == "done":
                            published = item[1]
                            clip.update(published)
                            action_button.set_state(True)
                            action_button.tooltip = "Published to Instagram · publish again"
                            account_name = published["instagram_username"]
                            where = f"@{account_name}" if account_name else "Instagram"
                            self.status.set(f"Published {name} to {where}.")
                            change_activity["finish"](activity_id, f"Published {name} to {where}.")
                            link = published["instagram_permalink"]
                            if link and messagebox.askyesno(
                                APP_NAME,
                                f"{name} is live on {where}.\n\n{link}\n\nOpen it in your browser?",
                            ):
                                webbrowser.open(link)
                            elif not link:
                                self._alert(f"{name} is live on {where}.", "info")
                            return
                        elif item[0] == "error":
                            action_button.set_state(True)
                            self.status.set(f"Could not publish {name} to Instagram.")
                            change_activity["finish"](
                                activity_id,
                                f"Publishing {name} to Instagram failed.",
                                keep_status=True,
                            )
                            self._alert(f"Could not publish {name} to Instagram.\n\n{item[1]}")
                            return
                except queue.Empty:
                    pass
                if parent.winfo_exists():
                    parent.after(150, poll)

            self._start_request(worker)
            parent.after(150, poll)

        def _edit_clip_post_text(
            self, clip, post_label, parent, copy_button=None, editor_frame=None
        ):
            if editor_frame is None or not editor_frame.winfo_exists():
                return
            post_label.pack_forget()
            # The editor and its scrollbar share one frame: a post longer than
            # the fixed-height panel scrolls instead of running off its bottom.
            editor_box = tk.Frame(editor_frame, bg=SURF2)
            editor = tk.Text(
                editor_box,
                height=6,
                wrap="word",
                undo=True,
                bg=SURF,
                fg=FG,
                insertbackground=FG,
                selectbackground=ACCENT_P,
                relief="flat",
                padx=px(10),
                pady=px(8),
                font=(SANS, 9),
            )
            # The panel has a fixed height: Save/Cancel are packed first at the
            # bottom so the editor takes the rest and scrolls inside it.
            controls = tk.Frame(editor_frame, bg=SURF2)
            controls.pack(side="bottom", fill="x", padx=px(10), pady=(0, px(9)))
            editor_box.pack(fill="both", expand=True, padx=px(10), pady=(0, px(7)))
            editor_scroll = ttk.Scrollbar(
                editor_box,
                orient="vertical",
                command=editor.yview,
                style="Dark.Vertical.TScrollbar",
            )
            editor.configure(yscrollcommand=editor_scroll.set)
            editor_scroll.pack(side="right", fill="y")
            editor.pack(side="left", fill="both", expand=True)
            editor.insert("1.0", clip.get("post_text", ""))
            error_label = tk.Label(
                editor_frame,
                bg=SURF2,
                fg=WARN,
                font=(SANS, 8),
                justify="left",
                wraplength=px(420),
            )

            def close_editor():
                editor_box.destroy()
                error_label.destroy()
                controls.destroy()
                post_label.pack(fill="x", padx=px(10), pady=(0, px(9)))

            def save():
                try:
                    saved = save_clip_post_text(
                        clip.get("project_dir") or Path(clip["path"]).parent,
                        clip["path"],
                        editor.get("1.0", "end-1c"),
                    )
                except Exception as exc:
                    error_label.configure(text=str(exc))
                    error_label.pack(fill="x", padx=px(10), pady=(0, px(6)))
                    self.status.set(f"Could not save post text: {exc}")
                    return
                clip["post_text"] = saved
                clip["post_text_error"] = ""
                self._set_card_post(post_label, card_post_preview(saved), FG, full_text=saved)
                if copy_button is not None:
                    copy_button.set_state(True)
                self.status.set("Post text saved to the project.")
                if getattr(self, "clip_notice", None) is not None:
                    self.clip_notice.set("Post text saved")
                close_editor()

            Btn(
                controls,
                "Cancel",
                close_editor,
                "secondary",
                padx=10,
                height=30,
                parent_bg=SURF2,
            ).pack(side="right", padx=(px(6), 0))
            Btn(
                controls,
                "Save",
                save,
                "primary",
                padx=12,
                height=30,
                parent_bg=SURF2,
            ).pack(side="right")
            editor.focus_set()

        def _copy_clip_text(self, clip, window):
            post_text = clean_post_text(clip.get("post_text", ""))
            if not post_text:
                error = clip.get("post_text_error") or "This clip has no post text yet."
                self.status.set(str(error))
                return
            window.clipboard_clear()
            window.clipboard_append(post_text)
            self.status.set("Post text copied.")
            if getattr(self, "clip_notice", None) is not None:
                self.clip_notice.set("Post copied")

        def _download_clip(self, clip):
            path = Path(clip["path"])
            if path.exists():
                reveal_in_explorer(path)
                self.status.set(f"Clip is saved locally: {path}")
                if getattr(self, "clip_notice", None) is not None:
                    self.clip_notice.set("Clip opened in File Explorer")

        def _export_clip_cover(self, clip, parent=None):
            """Copy just the cover PNG next to the clip and select it in Explorer."""
            source = self._cover_directory(clip) / "instagram-cover.png"
            if not source.is_file():
                dark_dialog(
                    parent or self,
                    APP_NAME,
                    "This clip has no cover yet. Use Cover to create one, then save it.",
                    "info",
                )
                return
            target = cover_export_path(clip["path"])
            shutil.copy2(source, target)
            reveal_in_explorer(target)
            self.status.set(f"Cover exported: {target}")
            if getattr(self, "clip_notice", None) is not None:
                self.clip_notice.set("Cover exported and opened in File Explorer")

        def _cover_directory(self, clip):
            project_dir = Path(clip.get("project_dir") or Path(clip["path"]).parent)
            cover_name = (
                re.sub(r"[^\w.-]+", "_", Path(clip.get("path", "Instagram Reel")).stem).strip("._")
                or "clip"
            )
            return project_dir / "covers" / cover_name

        def _load_reel_cover_thumbnail(self, clip, poster_box):
            cover_dir = self._cover_directory(clip)
            cover_path = cover_dir / "instagram-cover.png"
            metadata_path = cover_dir / "cover.json"
            try:
                metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
                if not metadata.get("provider") or not cover_path.is_file():
                    return False
                # Use a fresh Tk image handle on every reload so regenerated
                # cover files never leave an older thumbnail in the gallery.
                from PIL import Image, ImageOps, ImageTk

                with Image.open(cover_path) as opened:
                    preview = ImageOps.fit(
                        opened.convert("RGB"),
                        (px(152), px(270)),
                        method=Image.Resampling.LANCZOS,
                        centering=(0.5, 0.5),
                    )
                photo = ImageTk.PhotoImage(preview, name=f"mwn_cover_{time.time_ns()}")
                for child in poster_box.winfo_children():
                    child.destroy()
                label = tk.Label(
                    poster_box, image=photo, bg=T["poster_bg"], borderwidth=0, highlightthickness=0
                )
                label.image = photo
                label.pack(fill="both", expand=True)
                poster_box.image = photo
                return True
            except Exception:
                return False

        def _prepare_cover_clip(self, clip):
            project_dir = Path(clip.get("project_dir") or Path(clip["path"]).parent)
            if not clip.get("source_video"):
                try:
                    manifest = json.loads(
                        (project_dir / "project.json").read_text(encoding="utf-8")
                    )
                    clip["source_video"] = manifest.get("source_video")
                except Exception:
                    pass
            clip.setdefault("project_dir", str(project_dir))
            return project_dir

        def _ask_cover_text_and_regenerate(
            self,
            clip,
            poster_box,
            action_buttons,
            status,
            progress,
            parent,
            change_activity,
            also_post=None,
        ):
            """Ask for optional cover text, then regenerate the cover.

            Text typed here goes on the cover exactly as written (no ChatGPT
            call). Left empty, ChatGPT writes the title from the clip's SRT as
            before. The field starts with the text last used for this clip.

            ``also_post`` (2.9.7, "Prepare post"): a callable that starts the
            clip's post text at the same time as the cover.
            """
            if not parent.winfo_exists():
                return
            previous_text = ""
            try:
                previous_text = (
                    json.loads(
                        (self._cover_directory(clip) / "cover.json").read_text(encoding="utf-8")
                    ).get("custom_text", "")
                    or ""
                )
            except Exception:
                pass

            d = tk.Toplevel(parent)
            d.withdraw()
            d.title("Prepare post" if also_post else "Cover text")
            d.configure(bg=SURF)
            d.transient(parent)
            d.resizable(False, False)
            body = tk.Frame(d, bg=SURF, padx=px(26), pady=px(22))
            body.pack()
            tk.Label(
                body, text="COVER TEXT (OPTIONAL)", bg=SURF, fg=ACCENT_H, font=(SEMI, 8), anchor="w"
            ).pack(fill="x")
            tk.Label(
                body,
                text=(
                    "Type the exact text to put on the cover. Leave it empty and "
                    "ChatGPT writes a title from what is said in the clip."
                    + (
                        "\n\nChatGPT also writes this clip's post text at the same time."
                        if also_post
                        else ""
                    )
                    + "\n\nCost: usually "
                    + jobs.money(
                        jobs.usual_usd("covers") + (jobs.usual_usd("posts") if also_post else 0)
                    )
                    + (
                        ", a little less with your own cover text."
                        if also_post
                        else ", free with your own text."
                    )
                ),
                bg=SURF,
                fg=MUTED,
                font=(SANS, 9),
                justify="left",
                wraplength=px(380),
                anchor="w",
            ).pack(fill="x", pady=(px(4), px(10)))
            text_var = tk.StringVar(value=previous_text)
            entry_frame = tk.Frame(body, bg=SURF2, highlightbackground=BORDER, highlightthickness=1)
            entry_frame.pack(fill="x")
            entry = tk.Entry(
                entry_frame,
                textvariable=text_var,
                width=40,
                bg=SURF2,
                fg=FG,
                insertbackground=FG,
                relief="flat",
                bd=0,
                highlightthickness=0,
                font=(SANS, 11),
                selectbackground=ACCENT,
                selectforeground=T["on_accent"],
            )
            entry.pack(fill="x", padx=px(10), pady=px(8))
            buttons = tk.Frame(body, bg=SURF)
            buttons.pack(fill="x", pady=(px(18), 0))

            def create(event=None):
                custom_text = text_var.get().strip()
                d.destroy()
                self._regenerate_reel_cover(
                    clip,
                    poster_box,
                    action_buttons,
                    status,
                    progress,
                    parent,
                    change_activity,
                    custom_text=custom_text,
                )
                if also_post:
                    also_post()

            Btn(buttons, "Cancel", d.destroy, "secondary", padx=14, height=34, parent_bg=SURF).pack(
                side="right", padx=(px(6), 0)
            )
            Btn(
                buttons,
                "Create cover + post" if also_post else "Create cover",
                create,
                "primary",
                padx=16,
                height=34,
                parent_bg=SURF,
            ).pack(side="right")
            d.update_idletasks()
            x = parent.winfo_rootx() + (parent.winfo_width() - d.winfo_reqwidth()) // 2
            y = parent.winfo_rooty() + (parent.winfo_height() - d.winfo_reqheight()) // 2
            d.geometry(f"+{max(x, 0)}+{max(y, 0)}")
            d.deiconify()
            dark_titlebar(d, SURF)
            d.bind("<Return>", create)
            d.bind("<Escape>", lambda e: d.destroy())
            d.grab_set()
            entry.focus_set()
            entry.select_range(0, "end")

        def _regenerate_reel_cover(
            self,
            clip,
            poster_box,
            action_buttons,
            status,
            progress,
            parent,
            change_activity,
            caption_only=False,
            custom_text="",
            level="",
        ):
            if not parent.winfo_exists():
                return
            if not custom_text and not self._spending_ok():
                return
            project_dir = self._prepare_cover_clip(clip)
            for action_button in action_buttons:
                action_button.set_state(False)
            initial_detail = (
                "Creating the cover with your custom text…"
                if custom_text
                else "Regenerating this clip’s cover title…"
                if caption_only
                else "Making this clip's cover…"
            )
            activity_id = object()
            change_activity["start"](activity_id, "determinate", 0, initial_detail)
            updates = queue.Queue()

            def worker():
                try:
                    from .cover_generator import generate_reel_cover

                    with jobs.trying("covers", level or jobs.level("covers")):
                        result = generate_reel_cover(
                            clip,
                            project_dir=project_dir,
                            logo_path=(PROJECT_DIR / "logo.png"),
                            progress_cb=lambda pct, detail: updates.put(("progress", pct, detail)),
                            regenerate_caption_only=caption_only,
                            custom_text=custom_text,
                        )
                    updates.put(("done", result))
                except Exception as exc:
                    updates.put(("error", exc))

            def poll():
                if not parent.winfo_exists():
                    return
                try:
                    while True:
                        item = updates.get_nowait()
                        if item[0] == "progress":
                            _, value, detail = item
                            change_activity["update"](activity_id, detail, value)
                        elif item[0] == "done":
                            _, result = item
                            self._load_reel_cover_thumbnail(clip, poster_box)
                            action_name = "Cover title" if caption_only else "Instagram cover"
                            headline = (result.get("headline") or "").strip()
                            if result.get("custom_text"):
                                detail = f"{action_name} ready · Your text: {headline}"
                            else:
                                theme = (result.get("clip_theme") or "not given").strip()
                                detail = f"{action_name} ready · Theme: {theme} · Title: {headline}"
                            change_activity["finish"](activity_id, detail)
                            for action_button in action_buttons:
                                action_button.set_state(True)
                            return
                        elif item[0] == "error":
                            detail = f"Cover could not be generated: {item[1]}"
                            self.status.set(detail)
                            change_activity["finish"](activity_id, detail, keep_status=True)
                            for action_button in action_buttons:
                                action_button.set_state(True)
                            other = "" if level else self._backup_level("covers", item[1])
                            if other:
                                self._regenerate_reel_cover(
                                    clip,
                                    poster_box,
                                    action_buttons,
                                    status,
                                    progress,
                                    parent,
                                    change_activity,
                                    caption_only,
                                    custom_text,
                                    other,
                                )
                            return
                except queue.Empty:
                    pass
                parent.after(150, poll)

            self._start_request(worker)
            parent.after(150, poll)

        # ---------- studio header ----------
        def _finish_studio_header(self, title_row, project_title):
            """Show the project name beside the title and keep header buttons whole.

            ``section_header`` packs the title area first, so on a narrow window
            it took the width and the buttons packed after it overlapped
            ("Transcript" hidden behind "Redo clips"). Re-packing the title
            area last gives the buttons their width first. The project name
            then fills the space left, shortened with "…" when needed (the full
            name is shown on hover).
            """
            title_group = title_row.master
            title_group.pack_forget()
            # Its own size request is ignored, so a long name never pushes
            # the buttons; it fills the header's height and the leftover width.
            title_group.pack(side="left", fill="both", expand=True)
            title_group.pack_propagate(False)
            name = str(project_title or "").strip()
            if not name:
                return
            font = tkfont.Font(family=SANS, size=13)
            label = tk.Label(title_row, bg=BG, fg=MUTED, font=font, anchor="w")
            label.pack(side="left", padx=(px(16), 0), pady=(px(4), 0))
            tooltip_state = {"window": None}

            def fit(_event=None):
                if not label.winfo_exists():
                    return
                available = title_group.winfo_width() - label.winfo_x() - px(16)
                text = name
                if font.measure(text) > available:
                    while text and font.measure(text + "…") > available:
                        text = text[:-1]
                    text = text.rstrip() + "…" if text else ""
                label.configure(text=text)
                label.full_name_hidden = text != name

            def show_full(_event=None):
                if not getattr(label, "full_name_hidden", False) or tooltip_state["window"]:
                    return
                tip = tk.Toplevel(self)
                tip.overrideredirect(True)
                tk.Label(
                    tip,
                    text=name,
                    bg=SURF,
                    fg=FG,
                    font=(SANS, 10),
                    padx=px(10),
                    pady=px(6),
                    highlightthickness=1,
                    highlightbackground=BORDER,
                ).pack()
                tip.geometry(
                    f"+{label.winfo_rootx()}+{label.winfo_rooty() + label.winfo_height() + px(4)}"
                )
                tooltip_state["window"] = tip

            def hide_full(_event=None):
                tip, tooltip_state["window"] = tooltip_state["window"], None
                if tip is not None:
                    tip.destroy()

            pending = {"id": None}

            def schedule_fit(_event=None):
                # Measure after layout settles: on the first resize the label has
                # not been placed yet (x = 0) and the name looks like it fits.
                if pending["id"] is not None:
                    try:
                        label.after_cancel(pending["id"])
                    except tk.TclError:
                        pass
                pending["id"] = label.after(30, run_fit)

            def run_fit():
                pending["id"] = None
                fit()

            title_group.bind("<Configure>", schedule_fit, add="+")
            title_row.bind("<Configure>", schedule_fit, add="+")
            label.bind("<Enter>", show_full, add="+")
            label.bind("<Leave>", hide_full, add="+")
            schedule_fit()

        # ---------- community post panel ----------
        def _set_card_post(self, label, text, fg, full_text=None):
            label.full_text = str(text or "")
            # What the hover shows when the panel had to shorten the post.
            label.hover_text = str(full_text if full_text is not None else text or "")
            label.configure(fg=fg)
            if not getattr(label, "hover_bound", False):
                self._bind_shortened_post_hover(label)
                label.hover_bound = True
            self._fit_card_post(label)

        def _bind_shortened_post_hover(self, label):
            """Show the full post on hover, only while the panel shows it shortened."""
            state = {"show_after": None, "close_after": None, "window": None}

            def cancel(key):
                if state[key] is not None:
                    try:
                        label.after_cancel(state[key])
                    except tk.TclError:
                        pass
                    state[key] = None

            def dismiss():
                cancel("close_after")
                tip, state["window"] = state["window"], None
                if tip is not None:
                    try:
                        tip.destroy()
                    except tk.TclError:
                        pass

            def schedule_dismiss(_event=None):
                cancel("close_after")
                state["close_after"] = label.after(250, dismiss)

            def show():
                state["show_after"] = None
                if not getattr(label, "shortened", False) or not label.winfo_exists():
                    return
                dismiss()
                tip = tk.Toplevel(self)
                tip.overrideredirect(True)
                tip.configure(bg=BORDER)
                state["window"] = tip
                panel = tk.Frame(tip, bg=SURF, highlightthickness=1, highlightbackground=BORDER)
                panel.pack(fill="both", expand=True, padx=1, pady=1)
                tk.Label(
                    panel, text="Full post text", bg=SURF, fg=FG, font=(SEMI, 9), anchor="w"
                ).pack(fill="x", padx=px(10), pady=(px(8), px(5)))
                box = tk.Text(
                    panel,
                    width=56,
                    height=12,
                    wrap="word",
                    bg=SURF2,
                    fg=FG,
                    relief="flat",
                    padx=px(9),
                    pady=px(8),
                    font=(SANS, 10),
                )
                box.pack(fill="both", expand=True, padx=px(8), pady=(0, px(8)))
                box.insert("1.0", label.hover_text)
                box.configure(state="disabled")
                tip.bind("<Enter>", lambda _event: cancel("close_after"))
                tip.bind("<Leave>", schedule_dismiss)
                width, height = px(520), px(300)
                x = label.winfo_rootx()
                y = label.winfo_rooty() + label.winfo_height() + px(4)
                screen_width, screen_height = tip.winfo_screenwidth(), tip.winfo_screenheight()
                x = max(px(6), min(x, screen_width - width - px(6)))
                if y + height > screen_height - px(6):
                    y = max(px(6), label.winfo_rooty() - height - px(4))
                tip.geometry(f"{width}x{height}+{x}+{y}")

            def on_enter(_event=None):
                cancel("close_after")
                cancel("show_after")
                if getattr(label, "shortened", False):
                    state["show_after"] = label.after(450, show)

            def on_leave(_event=None):
                cancel("show_after")
                schedule_dismiss()

            label.bind("<Enter>", on_enter, add="+")
            label.bind("<Leave>", on_leave, add="+")

        def _fit_card_post(self, label):
            """Show as much of the post as fits the fixed-height panel.

            When it does not fit, the caption is shortened with "…" and the
            hashtag line is kept. Edit and Copy post text use the full text.
            """
            if not label.winfo_exists():
                return
            full = getattr(label, "full_text", "")
            panel = label.master
            header = panel.winfo_children()[0]
            available = (
                px(CARD_POST_PANEL_HEIGHT)
                - 2  # panel border
                - header.winfo_reqheight()
                - px(8 + 3)  # header padding
                - px(9)  # padding under the post
            )
            label.configure(text=full)
            label.shortened = False
            label.configure(cursor="")
            if label.winfo_reqheight() <= available or not full:
                return
            label.shortened = True
            label.configure(cursor="hand2")
            caption, separator, tags = full.rpartition("\n")
            if not separator or not tags.lstrip().startswith("#"):
                caption, tags = full, ""

            def shortened(count):
                text = caption[:count].rstrip(" ,;:—-") + "…"
                return text + ("\n" + tags if tags else "")

            low, high = 0, len(caption)
            while low < high:
                middle = (low + high + 1) // 2
                label.configure(text=shortened(middle))
                if label.winfo_reqheight() <= available:
                    low = middle
                else:
                    high = middle - 1
            label.configure(text=shortened(low))

        # ---------- transcripts ----------
        def _open_path(self, path):
            try:
                os.startfile(str(path))
            except OSError as exc:
                self._alert(f"Could not open {Path(path).name}: {exc}", "warn")

        def _popup_menu(self, anchor, items):
            """Open a menu under ``anchor``: (label, command) pairs, or None for a line."""
            if self.open_menu is not None:
                self.open_menu.destroy()
            menu = self.open_menu = tk.Menu(
                self,
                tearoff=0,
                bg=SURF,
                fg=FG,
                activebackground=ACCENT,
                activeforeground=T["on_accent"],
                disabledforeground=DIM,
                font=(SANS, 10),
            )
            for item in items:
                if item is None:
                    menu.add_separator()
                    continue
                label, command = item
                menu.add_command(
                    label=label, command=command, state="normal" if command else "disabled"
                )
            menu.tk_popup(anchor.winfo_rootx(), anchor.winfo_rooty() + anchor.winfo_height())

        def _transcript_menu_button(self, parent, project_dir):
            """Header button listing the project's Whisper transcript files."""
            if not project_dir or not Path(project_dir).is_dir():
                return None
            files = project_transcript_files(project_dir)
            if not files:
                return None
            items = [(label, lambda p=path: self._open_path(p)) for label, path in files]
            items += [None, ("Show in folder", lambda p=files[0][1]: reveal_in_explorer(p))]

            def show_menu():
                self._popup_menu(button, items)

            button = Btn(parent, "Transcript  ▾", show_menu, "secondary", height=36, parent_bg=BG)
            return button

        def _open_clip_transcript(self, clip):
            """Open Whisper's transcript for this clip's time range.

            Written from the project's saved Whisper segments (not the edited
            captions) next to the clip as "<clip> transcript.txt".
            """
            clip_path = Path(clip.get("path") or "")
            project_dir = Path(clip.get("project_dir") or clip_path.parent)
            try:
                payload = json.loads((project_dir / "transcript.json").read_text(encoding="utf-8"))
                text = clip_transcript_text(
                    payload.get("segments", []),
                    clip["start"],
                    clip["end"],
                    str(clip.get("title") or ""),
                    parts=clip.get("segments"),
                )
                target = clip_path.with_name(f"{clip_path.stem} transcript.txt")
                target.write_text(text, encoding="utf-8")
                self._open_path(target)
                return
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                pass
            # Older projects without transcript.json: the clip's own subtitles,
            # then the whole project transcript.
            for candidate in (Path(clip.get("srt") or ""), project_dir / "transcript.txt"):
                if candidate.name and candidate.is_file():
                    self._open_path(candidate)
                    return
            self._alert("No transcript file was found for this clip.", "warn")

        # ---------- Create / Redo clips (separate worker without Whisper) ----------
        def _start_clip_job(self, project_dir, redo=False):
            project_dir = Path(project_dir)
            if self._busy():
                self._alert(
                    "Another job is running (a transcription or clip creation). Wait for it to "
                    "finish, then try again. Only one runs at a time, so it gets the computer's "
                    "full memory.",
                    "warn",
                )
                return
            if self.whisper_jobs:
                self._alert(
                    "A clip is being transcribed again in the clip editor. Wait for it to "
                    "finish, then try again.",
                    "warn",
                )
                return
            try:
                manifest = json.loads((project_dir / "project.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self._alert("This project could not be read. It may have been moved or deleted.")
                return
            clips = [item for item in manifest.get("clips", []) if isinstance(item, dict)]
            longer = bool(self.allow_longer_clips.get())

            def on_off(value):
                return "on" if value else "off"

            options = (
                "Options (change them on the Create page):\n"
                f"• Longer clips (up to {LONG_CLIP_SECONDS} sec): {on_off(longer)}\n"
                f"• Random caption styles: {on_off(random_caption_styles_enabled())}"
            )
            if redo:
                message = (
                    "Find more clips in this project's saved transcript?\n\n"
                    f"All {len(clips)} existing clips are kept with their captions, trims, "
                    "covers and post text. The app looks for moments they don't cover; "
                    "any new clip that repeats one is skipped. "
                    "The talk is not transcribed again.\n\n"
                )
            else:
                message = "Create Instagram clips from this project's saved transcript?\n\n"
                if project_source_kind(manifest) == AUDIO_SOURCE:
                    message += (
                        "This project was transcribed without clips, so its video is "
                        "downloaded from YouTube first.\n\n"
                    )
                message += "The talk is not transcribed again.\n\n"
            if jobs.uses_chatgpt("clips"):
                message += f"ChatGPT chooses the clips: {jobs.level_label('clips')}.\n\n"
            else:
                message += "The clips are chosen on this PC, free.\n\n"
            if not messagebox.askyesno(APP_NAME, message + options):
                return
            if jobs.uses_chatgpt("clips") and not self._spending_ok():
                return
            self.cancelled = False
            self.finished = False
            self.clip_job_project = str(project_dir)
            self._set_busy(True)
            self._show_clip_job_progress(project_dir, manifest, redo)
            job = {"project_dir": str(project_dir), "allow_longer": longer, "redo": bool(redo)}
            try:
                self._spawn_worker(["--extract-clips", json.dumps(job)])
            except Exception as ex:
                self.q.put(
                    (
                        "clip_job_error",
                        {
                            "project_dir": str(project_dir),
                            "message": f"Could not start clip creation: {ex}",
                        },
                    )
                )

        def _show_clip_job_progress(self, project_dir, manifest, redo):
            for child in self.clips_page.winfo_children():
                child.destroy()
            win = tk.Frame(self.clips_page, bg=BG)
            win.pack(fill="both", expand=True)
            self.clips_view = win
            self.clips_project_dir = str(project_dir)
            self.notebook.select(self.clips_page)
            self.notebook.tab(self.clips_page, text=f"  {STUDIO_NAME}  ")
            head, title_row = section_header(
                win,
                STUDIO_BREADCRUMB,
                "Finding more clips" if redo else "Creating clips",
                str(manifest.get("title") or project_dir.name),
            )
            Btn(head, "Cancel", self._cancel, "secondary", height=36, parent_bg=BG).pack(
                side="right"
            )
            self._finish_studio_header(title_row, str(manifest.get("title") or project_dir.name))
            tk.Frame(win, bg=T["line"], height=1).pack(fill="x")
            panel = tk.Frame(win, bg=SURF, highlightthickness=1, highlightbackground=T["line"])
            panel.pack(fill="x", padx=px(26), pady=px(18))
            status = tk.StringVar(value="Starting clip creation…")
            tk.Label(
                panel,
                textvariable=status,
                bg=SURF,
                fg=FG,
                font=(SANS, 10),
                anchor="w",
                justify="left",
                wraplength=px(900),
            ).pack(fill="x", padx=px(18), pady=(px(16), px(8)))
            bar = ttk.Progressbar(
                panel, mode="determinate", maximum=100, style="Dark.Horizontal.TProgressbar"
            )
            bar.pack(fill="x", padx=px(18), pady=(0, px(10)))
            tk.Label(
                panel,
                text=(
                    "You can keep using the app meanwhile. Clips appear here as soon as they "
                    "are ready."
                ),
                bg=SURF,
                fg=MUTED,
                font=(SANS, 9),
                anchor="w",
                justify="left",
                wraplength=px(900),
            ).pack(fill="x", padx=px(18), pady=(0, px(16)))
            self.clip_job_view = {"frame": win, "status": status, "bar": bar}

        def _update_clip_job_view(self, status=None, bar=None):
            view = self.clip_job_view
            if not view or not view["frame"].winfo_exists():
                return
            if status is not None:
                view["status"].set(status)
            if bar is not None:
                try:
                    view["bar"].configure(value=max(0, min(100, float(bar))))
                except (TypeError, ValueError):
                    pass

        def _finish_clip_job(self, message=None):
            """Leave clip-job mode; reopen the project if its progress view is still shown."""
            project_dir = self.clip_job_project
            still_progress = bool(self.clip_job_view and self.clip_job_view["frame"].winfo_exists())
            self.clip_job_project = None
            self.clip_job_view = None
            self.bar.set(0, instant=True)
            self.pct.config(text="")
            self._set_busy(False)
            if message:
                self.status.set(message)
            if project_dir and Path(project_dir, "project.json").exists():
                if still_progress:
                    self._open_project({"_dir": project_dir})
            elif still_progress:
                self._show_clip_welcome()
            self._show_projects(select=False)

        def _saved_projects(self):
            """Every saved project's manifest (with ``_dir``), newest first."""
            projects = []
            if PROJECTS_DIR.exists():
                for manifest_path in PROJECTS_DIR.glob("*/project.json"):
                    if (manifest_path.parent / DELETED_MARKER).exists():
                        continue
                    try:
                        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                        manifest["_dir"] = str(manifest_path.parent)
                        projects.append(manifest)
                    except Exception:
                        pass
            projects.sort(key=lambda item: item.get("created", ""), reverse=True)
            return projects

        def _project_switcher_button(self, parent, current_dir):
            """Studio header button: a searchable list of every saved project (2.9.11)."""
            holder = []
            button = Btn(
                parent,
                "Switch project ▾",
                lambda: self._toggle_project_switcher(holder[0], current_dir),
                "secondary",
                height=36,
                parent_bg=BG,
            )
            holder.append(button)
            return button

        def _close_project_switcher(self):
            popup = getattr(self, "project_switcher", None)
            self.project_switcher = None
            if popup is not None:
                self.project_switcher_closed_at = time.monotonic()
                try:
                    popup.destroy()
                except tk.TclError:
                    pass

        def _toggle_project_switcher(self, anchor, current_dir):
            if getattr(self, "project_switcher", None) is not None:
                self._close_project_switcher()
                return
            # Pressing the button while the list is open first closes it
            # (focus left the list): that press must not reopen it.
            if time.monotonic() - getattr(self, "project_switcher_closed_at", 0.0) < 0.4:
                return
            projects = self._saved_projects()
            current = str(Path(current_dir)) if current_dir else ""
            popup = tk.Toplevel(self)
            popup.overrideredirect(True)
            popup.transient(self)
            popup.configure(bg=BORDER)
            self.project_switcher = popup
            box = tk.Frame(popup, bg=SURF)
            box.pack(fill="both", expand=True, padx=1, pady=1)
            query = tk.StringVar()
            search_row = tk.Frame(box, bg=SURF)
            search_row.pack(fill="x", padx=px(10), pady=(px(10), px(6)))
            tk.Label(search_row, text="Search", bg=SURF, fg=MUTED, font=(SEMI, 8)).pack(
                anchor="w", pady=(0, px(3))
            )
            entry = tk.Entry(
                search_row,
                textvariable=query,
                bg=SURF2,
                fg=FG,
                insertbackground=FG,
                relief="flat",
                font=(SANS, 10),
                highlightthickness=1,
                highlightbackground=BORDER,
                highlightcolor=ACCENT,
            )
            entry.pack(fill="x", ipady=px(5))
            list_row = tk.Frame(box, bg=SURF)
            list_row.pack(fill="both", expand=True, padx=px(10), pady=(0, px(6)))
            listbox = tk.Listbox(
                list_row,
                bg=SURF,
                fg=FG,
                selectbackground=ACCENT,
                selectforeground=T["on_accent"],
                activestyle="none",
                relief="flat",
                highlightthickness=0,
                borderwidth=0,
                font=(SANS, 10),
                height=12,
                exportselection=False,
            )
            scrollbar = ttk.Scrollbar(
                list_row,
                orient="vertical",
                command=listbox.yview,
                style="Dark.Vertical.TScrollbar",
            )
            listbox.configure(yscrollcommand=scrollbar.set)
            listbox.pack(side="left", fill="both", expand=True)
            scrollbar.pack(side="right", fill="y")
            hint = tk.Label(
                box,
                text="",
                bg=SURF,
                fg=MUTED,
                font=(SANS, 8),
                anchor="w",
            )
            hint.pack(fill="x", padx=px(10), pady=(0, px(8)))
            shown = []

            def refresh(*_args):
                shown[:] = filter_projects(projects, query.get())
                listbox.delete(0, "end")
                for project in shown:
                    is_current = str(Path(project["_dir"])) == current
                    label = str(project.get("title") or Path(project["_dir"]).name)
                    listbox.insert(
                        "end",
                        f"{label}   —   {project_summary(project)}"
                        + ("   (open)" if is_current else ""),
                    )
                    if is_current:
                        listbox.itemconfigure("end", fg=MUTED)
                if shown:
                    listbox.selection_set(0)
                    listbox.see(0)
                hint.configure(
                    text=(
                        f"{len(shown)} of {len(projects)} projects  ·  ↑↓ to choose, "
                        "Enter to open, Esc to close"
                        if shown
                        else "No project matches your search."
                    )
                )

            def move(step):
                if not shown:
                    return "break"
                selected = listbox.curselection()
                index = (selected[0] if selected else -1) + step
                index = max(0, min(len(shown) - 1, index))
                listbox.selection_clear(0, "end")
                listbox.selection_set(index)
                listbox.see(index)
                return "break"

            def open_selected(_event=None):
                selected = listbox.curselection()
                if not shown or not selected:
                    return "break"
                target = shown[selected[0]]["_dir"]
                self._close_project_switcher()
                if str(Path(target)) != current:
                    self._open_project({"_dir": target})
                return "break"

            def close_if_outside():
                if getattr(self, "project_switcher", None) is not popup:
                    return
                focused = self.focus_get()
                if focused is None or not str(focused).startswith(str(popup)):
                    self._close_project_switcher()

            query.trace_add("write", refresh)
            entry.bind("<Down>", lambda _e: move(1))
            entry.bind("<Up>", lambda _e: move(-1))
            entry.bind("<Next>", lambda _e: move(10))
            entry.bind("<Prior>", lambda _e: move(-10))
            entry.bind("<Return>", open_selected)
            listbox.bind("<Return>", open_selected)
            listbox.bind("<Double-Button-1>", open_selected)
            listbox.bind("<ButtonRelease-1>", open_selected)
            popup.bind("<Escape>", lambda _e: self._close_project_switcher())
            # Clicking anywhere else (or switching windows) closes it.
            popup.bind("<FocusOut>", lambda _e: popup.after(80, close_if_outside))
            refresh()

            width = px(560)
            popup.update_idletasks()
            x = anchor.winfo_rootx() + anchor.winfo_width() - width
            x = max(self.winfo_rootx() + px(8), x)
            y = anchor.winfo_rooty() + anchor.winfo_height() + px(4)
            popup.geometry(f"{width}x{popup.winfo_reqheight()}+{x}+{y}")
            popup.lift()
            entry.focus_force()

        def _show_projects(self, select=True):
            for child in self.projects_page.winfo_children():
                child.destroy()
            view = tk.Frame(self.projects_page, bg=BG)
            view.pack(fill="both", expand=True)
            self.projects_view = view
            if PROJECTS_DIR.exists():
                # Finish removing projects deleted earlier (files that were
                # locked then) and empty leftover folders.
                sweep_deleted_projects(PROJECTS_DIR)
            projects = self._saved_projects()
            self.notebook.tab(self.projects_page, text=f"  Projects · {len(projects)}  ")
            projects_button = self.workspace_nav_buttons.get(self.projects_page)
            if projects_button is not None:
                projects_button.set_text(
                    "Projects" if not projects else f"Projects · {len(projects)}"
                )
            head, _ = section_header(
                view,
                "MWN  /  LIBRARY",
                "Saved projects",
                f"{len(projects)} projects · stored on this PC",
            )
            Btn(
                head,
                "New transcription",
                lambda: self.notebook.select(self.home_page),
                "primary",
                height=36,
                parent_bg=BG,
            ).pack(side="right")
            list_shell = tk.Frame(view, bg=BG)
            list_shell.pack(fill="both", expand=True, padx=px(26), pady=(0, px(24)))
            if projects:
                canvas = tk.Canvas(list_shell, bg=BG, highlightthickness=0)
                scrollbar = ttk.Scrollbar(
                    list_shell,
                    orient="vertical",
                    command=canvas.yview,
                    style="Dark.Vertical.TScrollbar",
                )
                area = tk.Frame(canvas, bg=BG)
                canvas_window = canvas.create_window((0, 0), window=area, anchor="nw")
                canvas.configure(yscrollcommand=scrollbar.set)
                canvas.pack(side="left", fill="both", expand=True)
                scrollbar.pack(side="right", fill="y")

                def sync_project_canvas(_event=None):
                    # Same as the clip gallery: the scroll area starts exactly
                    # at the first project (y=0) and is never shorter than the
                    # visible area, so there is no empty space to scroll into
                    # above the first project (or below a short list).
                    try:
                        if not canvas.winfo_exists():
                            return
                        was_at_top = canvas.yview()[0] <= 0.000001
                        width = max(1, canvas.winfo_width())
                        if int(float(canvas.itemcget(canvas_window, "width") or 0)) != width:
                            canvas.itemconfigure(canvas_window, width=width)
                        canvas.coords(canvas_window, 0, 0)
                        area.update_idletasks()
                        height = max(area.winfo_reqheight(), canvas.winfo_height(), 1)
                        canvas.configure(scrollregion=(0, 0, width, height))
                        if was_at_top:
                            canvas.yview_moveto(0.0)
                    except (tk.TclError, ValueError):
                        return

                area.bind("<Configure>", lambda _e: canvas.after_idle(sync_project_canvas))
                canvas.bind("<Configure>", lambda _e: canvas.after_idle(sync_project_canvas))

                # Keep project history scrollable while the pointer is over a
                # project card, just like the clip gallery.
                wheel_tag = f"ProjectListWheel{id(canvas)}"
                wheel_fraction = [0.0]

                def scroll_project_units(units):
                    if not units:
                        return
                    if units < 0 and canvas.yview()[0] <= 0.000001:
                        # Keep upward wheel gestures from exposing space above
                        # the first project.
                        canvas.yview_moveto(0.0)
                        return
                    canvas.yview_scroll(units, "units")

                def scroll_projects(event):
                    button_number = getattr(event, "num", None)
                    if button_number == 4:
                        scroll_project_units(-3)
                    elif button_number == 5:
                        scroll_project_units(3)
                    else:
                        delta = getattr(event, "delta", 0)
                        if delta:
                            wheel_fraction[0] += -delta / 30.0
                            units = int(wheel_fraction[0])
                            if units:
                                wheel_fraction[0] -= units
                                scroll_project_units(units)
                    return "break"

                canvas.bind_class(wheel_tag, "<MouseWheel>", scroll_projects)
                canvas.bind_class(wheel_tag, "<Button-4>", scroll_projects)
                canvas.bind_class(wheel_tag, "<Button-5>", scroll_projects)

                def attach_project_wheel(widget):
                    tags = widget.bindtags()
                    if wheel_tag not in tags:
                        widget.bindtags((wheel_tag,) + tags)
                    for child in widget.winfo_children():
                        attach_project_wheel(child)

            else:
                area = tk.Frame(list_shell, bg=BG)
                area.pack(fill="both", expand=True)
            if not projects:
                empty = tk.Frame(
                    area,
                    bg=SURF,
                    highlightthickness=1,
                    highlightbackground=T["line"],
                )
                empty.pack(fill="x", pady=px(4))
                tk.Label(
                    empty,
                    text="Your library is ready",
                    bg=SURF,
                    fg=FG,
                    font=(SEMI, 15),
                ).pack(anchor="w", padx=px(22), pady=(px(20), px(5)))
                tk.Label(
                    empty,
                    text="Every transcription is saved here as a project, so you can return to its transcript, create or redo clips, and reopen captions, covers and exports.",
                    bg=SURF,
                    fg=MUTED,
                    font=(SANS, 10),
                    wraplength=px(700),
                    justify="left",
                ).pack(anchor="w", padx=px(22), pady=(0, px(20)))
                if select:
                    self.notebook.select(self.projects_page)
                return
            for project in projects:
                row = tk.Frame(
                    area,
                    bg=SURF,
                    highlightbackground=T["line"],
                    highlightthickness=1,
                )
                row.pack(fill="x", pady=(0, px(10)))
                details = tk.Frame(row, bg=SURF)
                details.pack(side="left", fill="x", expand=True, padx=px(16), pady=px(14))
                project_title = str(project.get("title", "Video"))
                title_label = tk.Label(
                    details,
                    text=project_title,
                    bg=SURF,
                    fg=FG,
                    font=(SEMI, 11),
                    anchor="w",
                    justify="left",
                    cursor="hand2",
                )
                title_label.pack(anchor="w")
                title_label.bind("<Button-1>", lambda _event, p=project: self._open_project(p))
                tk.Label(
                    details,
                    text=project_summary(project),
                    bg=SURF,
                    fg=MUTED,
                    font=(SANS, 9),
                ).pack(anchor="w", pady=(px(4), 0))
                actions = tk.Frame(row, bg=SURF)
                actions.pack(side="right", padx=px(12), pady=px(10))
                Btn(
                    actions,
                    "Open clips" if project.get("clips") else "Open",
                    lambda p=project: self._open_project(p),
                    "primary",
                    height=34,
                ).pack(side="left", padx=(0, px(7)))
                tk.Button(
                    actions,
                    text="Delete",
                    command=lambda p=Path(project["_dir"]), w=view: self._delete_project(p, w),
                    bg=SURF,
                    fg=T["danger_fg"],
                    activebackground=T["danger_bg_active"],
                    activeforeground=T["danger_fg_active"],
                    relief="flat",
                    bd=0,
                    highlightthickness=1,
                    highlightbackground=T["danger_border"],
                    padx=px(12),
                    pady=px(8),
                    cursor="hand2",
                    font=(SEMI, 9),
                ).pack(side="left")
            if projects:
                attach_project_wheel(area)
            if select:
                self.notebook.select(self.projects_page)

        def _open_project(self, project, select=True):
            current_dir = Path(project.get("_dir") or PROJECTS_DIR)
            # Always start from the saved manifest: the caller's copy may be older
            # than post text the background job saved since it was read.
            try:
                saved = json.loads((current_dir / "project.json").read_text(encoding="utf-8"))
                if isinstance(saved, dict):
                    project = {**saved, "_dir": str(current_dir)}
            except (OSError, ValueError):
                pass
            old_source = project.get("source_video")
            old_dir = Path(old_source).parent if old_source else current_dir

            project["source_video"] = _rebase_project_path(
                project.get("source_video"), old_dir, current_dir
            )
            for field in (
                "transcript_srt",
                "transcript_json",
                "transcript_txt",
                "transcript_timestamps",
            ):
                if project.get(field):
                    project[field] = _rebase_project_path(project.get(field), old_dir, current_dir)
            for clip in project.get("clips", []):
                clip_dir = Path(clip.get("project_dir") or old_dir)
                for field in ("path", "poster", "srt", "source_video"):
                    clip[field] = _rebase_project_path(clip.get(field), clip_dir, current_dir)
                clip["project_dir"] = str(current_dir)
            try:
                saved_manifest = {key: value for key, value in project.items() if key != "_dir"}
                write_json_atomic(current_dir / "project.json", saved_manifest)
            except OSError:
                pass
            for metadata_path in current_dir.rglob("cover.json"):
                try:
                    cover = json.loads(metadata_path.read_text(encoding="utf-8"))
                    cover_source = cover.get("source_video")
                    cover_old_dir = Path(cover_source).parent if cover_source else old_dir
                    for field in ("source_video", "cover_path", "output_dir"):
                        cover[field] = _rebase_project_path(
                            cover.get(field), cover_old_dir, current_dir
                        )
                    write_json_atomic(metadata_path, cover)
                except (OSError, ValueError):
                    continue
            result = dict(
                clips=project.get("clips", []),
                errors=[project["last_clip_error"]]
                if project.get("last_clip_error") and not project.get("clips")
                else [],
                folder=str(current_dir),
                project_dir=str(current_dir),
            )
            self._show_clips(result, select=select)

        def _delete_project(self, path, window=None):
            path = Path(path)
            if not path.exists():
                return
            if self.clip_job_project and Path(self.clip_job_project) == path:
                self._alert("Clips are being created for this project. Cancel that first.", "warn")
                return
            if not messagebox.askyesno(
                APP_NAME, f"Delete this entire project and its local video/clips?\n\n{path.name}"
            ):
                return
            leftovers = delete_project_folder(path)
            if leftovers:
                # Locked by another program (e.g. a clip playing in a video
                # player). The folder is marked deleted and hidden; the app
                # removes the rest the next time it lists projects.
                shown = "\n".join(leftovers[:5]) + ("\n…" if len(leftovers) > 5 else "")
                messagebox.showwarning(
                    APP_NAME,
                    "The project was removed from the app, but these files are open in "
                    "another program and will be deleted automatically once it is closed:"
                    f"\n\n{shown}",
                )
            # Clear the studio if it shows this project, wherever the delete
            # came from (Projects page or the studio itself).
            if self._clips_show_deleted_project(path):
                self._show_clip_welcome()
            if (
                window
                and window.winfo_exists()
                and window
                not in (
                    getattr(self, "projects_view", None),
                    getattr(self, "clips_view", None),
                )
            ):
                window.destroy()
            self._show_projects(select=False)
            self.status.set(f"Deleted project: {path.name}")

        def _delete_clip(self, clip, window):
            path = Path(clip["path"])
            if not messagebox.askyesno(APP_NAME, f"Delete this saved clip?\n\n{path.name}"):
                return
            project_dir = Path(clip.get("project_dir", path.parent))
            for candidate in (path, Path(clip.get("poster", "")), Path(clip.get("srt", ""))):
                try:
                    if candidate and candidate.exists() and candidate.is_file():
                        candidate.unlink()
                except Exception:
                    pass
            shutil.rmtree(path.parent / (path.stem + "_captions"), ignore_errors=True)
            cover_name = re.sub(r"[^\w.-]+", "_", path.stem).strip("._")
            shutil.rmtree(project_dir / "covers" / cover_name, ignore_errors=True)
            manifest_path = project_dir / "project.json"
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                manifest["clips"] = [
                    item for item in manifest.get("clips", []) if item.get("path") != str(path)
                ]
                write_json_atomic(manifest_path, manifest)
            except Exception:
                manifest = None
            if window.winfo_exists():
                window.destroy()
            self.status.set(f"Deleted clip: {path.name}")
            if manifest:
                manifest["_dir"] = str(project_dir)
                self._open_project(manifest)
            else:
                self._show_clips({"clips": [], "errors": [], "project_dir": str(project_dir)})

        def _retranscribe_clip_srt(self, clip, progress_cb, splitting_cb=None):
            """Transcribe a clip again with Whisper; returns ``(srt_text, review)``.

            Runs on a worker thread. The caller has already added one to
            ``whisper_jobs`` (on the UI thread, so a clip job cannot start in
            between); it is released here as soon as Whisper is done.
            """
            try:
                if clip.get("segments"):
                    # A stitched clip: transcribe the rendered clip itself,
                    # which holds only the kept parts on the timeline its
                    # captions use (2.9.0).
                    from .clip_engine import clip_output_duration

                    fresh_srt = transcribe_clip_window(
                        clip["path"],
                        0.0,
                        clip_output_duration(clip),
                        clip.get("language"),
                        progress_cb,
                    )
                else:
                    fresh_srt = transcribe_clip_window(
                        clip["source_video"],
                        clip["start"],
                        clip["end"],
                        clip.get("language"),
                        progress_cb,
                    )
            finally:
                # transcribe_clip_window has released Whisper.
                with self.whisper_lock:
                    self.whisper_jobs -= 1
            if splitting_cb:
                splitting_cb()
            from .clip_engine import optimize_caption_srt

            # Splits to 7 words and flags Arabic/religious wording; no AI
            # cleanup (removed in 2.8.20).
            optimized, review = optimize_caption_srt(fresh_srt)
            if clip.get("context_label") and clip.get("context_pronoun"):
                from .clip_context import annotate_pronoun

                # Keep "He [the Prophet ﷺ] …" from clip creation.
                optimized = annotate_pronoun(
                    optimized, clip["context_pronoun"], clip["context_label"]
                )[0]
            return optimized, review

        def _open_clip_editor(self, clip, parent=None):
            """Video, trim and captions for one clip in one window (2.9.9).

            The window is a separate Qt process (Tk cannot play video with
            sound). It sends "retranscribe" and "save" requests over a pipe;
            this app does the work (Whisper, trimming, re-rendering) and
            answers with progress, new captions, "done" or an error. The clip
            stays open in the window after each save. It replaced the separate
            Preview & trim window and Edit captions tab in 2.9.10.
            """
            from . import srt_edit

            clip_path = Path(clip.get("path", ""))
            srt_path = Path(clip.get("srt", ""))
            if not clip_path.is_file() or not srt_path.is_file():
                self._alert("This clip's video or captions file is missing.")
                return
            self.clip_editors = getattr(self, "clip_editors", {})
            key = str(clip_path)
            existing = self.clip_editors.get(key)
            if existing and existing["process"].poll() is None:
                self.status.set("This clip is already open in the Clip editor window.")
                return
            preview_script = PROJECT_DIR / "media_preview.py"
            if not preview_script.is_file():
                self._alert(
                    "The media preview component is missing. Rerun Install.bat to repair the app."
                )
                return
            project_dir = str(clip.get("project_dir") or clip_path.parent)
            clip.setdefault("project_dir", project_dir)
            log_handle = tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace")
            python = Path(sys.executable)
            if python.name.lower() == "pythonw.exe" and python.with_name("python.exe").is_file():
                python = python.with_name("python.exe")
            try:
                process = subprocess.Popen(
                    [
                        str(python),
                        str(preview_script),
                        "--edit",
                        "--media",
                        str(clip_path),
                        "--srt",
                        str(srt_path),
                        "--title",
                        clip_path.stem,
                    ],
                    cwd=str(preview_script.parent),
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=log_handle,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except Exception as exc:
                log_handle.close()
                self._alert(f"Could not open the clip editor: {exc}")
                return
            incoming = queue.Queue()
            send_lock = threading.Lock()
            session = {"process": process, "busy": False}
            self.clip_editors[key] = session

            def send(payload):
                try:
                    with send_lock:
                        process.stdin.write(srt_edit.encode_message(payload).encode("utf-8"))
                        process.stdin.flush()
                except (OSError, ValueError):
                    pass

            def read_messages():
                for raw in process.stdout:
                    payload = srt_edit.decode_message(raw.decode("utf-8", errors="replace"))
                    if payload is not None:
                        incoming.put(payload)
                incoming.put({"type": "exited"})

            def refresh_gallery():
                # Only when the studio shows this project: it reloads from disk.
                if str(getattr(self, "clips_project_dir", "") or "") == project_dir:
                    self._open_project({"_dir": project_dir}, select=False)

            def retranscribe():
                if self.clip_job_project:
                    send(
                        {
                            "type": "error",
                            "message": "Clip creation is running. Re-transcribe once it has finished.",
                        }
                    )
                    return
                session["busy"] = True
                with self.whisper_lock:
                    self.whisper_jobs += 1

                def worker():
                    try:
                        srt_text, review = self._retranscribe_clip_srt(
                            clip,
                            lambda percent, message, *_: send(
                                {"type": "progress", "message": f"{message} ({percent:.0f}%)"}
                            ),
                            lambda: send(
                                {"type": "progress", "message": "Splitting the new captions…"}
                            ),
                        )
                        clip["caption_review"] = review
                        send(
                            {
                                "type": "captions",
                                "srt": srt_text,
                                "message": "New captions are in. Review them, then press Save.",
                            }
                        )
                    except Exception as exc:
                        send({"type": "error", "message": f"Re-transcription failed: {exc}"})
                    finally:
                        session["busy"] = False

                self._start_request(worker)

            def save(request):
                session["busy"] = True

                def worker():
                    try:
                        from .clip_engine import (
                            rerender_clip,
                            trim_caption_srt,
                            trim_rendered_clip,
                            trimmed_clip,
                        )

                        left = float(request.get("trim_start", 0.0))
                        right = float(request.get("trim_end", 0.0))
                        duration = float(request.get("duration") or right)
                        edited = str(request.get("srt", ""))
                        saved_srt = srt_path.read_text(encoding="utf-8-sig", errors="replace")
                        # Decided again here from the file on disk, not trusted
                        # from the window.
                        new_style = bool(request.get("new_style", True))
                        plan = srt_edit.plan_clip_edit(
                            saved_srt, edited, duration, left, right, new_style
                        )

                        def progress(fraction, label):
                            value = max(0, min(100, int(fraction * 100)))
                            send({"type": "progress", "message": f"{label}… {value}%"})

                        if plan["action"] == "none":
                            send({"type": "done", "srt": saved_srt, "message": "Nothing to save."})
                            return
                        if plan["action"] == "trim":
                            # Captions unchanged: cut the rendered clip (fast, same look).
                            updated = trimmed_clip(clip, left, right)
                            trim_rendered_clip(
                                updated, left, right, lambda f: progress(f, "Trimming clip")
                            )
                            new_srt = trim_caption_srt(saved_srt, left, right)
                            srt_path.write_text(new_srt, encoding="utf-8")
                            message = "Trim saved."
                        else:
                            # Edited captions, or a trim with a new caption
                            # style: render again from the source; a trim is
                            # applied in the same pass. The checkbox decides
                            # the caption look (2.9.15).
                            updated = (
                                trimmed_clip(clip, left, right) if plan["trimmed"] else dict(clip)
                            )
                            if plan["trimmed"]:
                                edited = trim_caption_srt(edited, left, right)
                            updated["caption_review"] = []
                            rerender_clip(
                                updated["source_video"],
                                updated,
                                edited,
                                updated.get("language", "en"),
                                lambda f: progress(f, "Updating the clip"),
                                new_style=new_style,
                            )
                            message = (
                                (
                                    "Captions saved and clip updated"
                                    if plan["captions_changed"]
                                    else "Trim saved and clip updated"
                                    if plan["trimmed"]
                                    else "Clip updated"
                                )
                                + (
                                    " with the trim"
                                    if plan["trimmed"] and plan["captions_changed"]
                                    else ""
                                )
                                + (
                                    " in a new caption style."
                                    if new_style
                                    else " in the same caption style."
                                )
                            )
                        update_saved_clip(project_dir, updated["path"], updated)
                        clip.update({k: v for k, v in updated.items() if k not in POST_COPY_FIELDS})
                        send(
                            {
                                "type": "done",
                                "srt": srt_path.read_text(encoding="utf-8-sig", errors="replace"),
                                "message": message + " The clip stays open here.",
                            }
                        )
                        incoming.put({"type": "_refresh"})
                    except Exception as exc:
                        send({"type": "error", "message": f"Could not save: {exc}"})
                    finally:
                        session["busy"] = False

                self._start_request(worker)

            def drain():
                while True:
                    try:
                        payload = incoming.get_nowait()
                    except queue.Empty:
                        break
                    kind = payload.get("type")
                    if kind == "retranscribe" and not session["busy"]:
                        retranscribe()
                    elif kind == "save" and not session["busy"]:
                        save(payload)
                    elif kind == "_refresh":
                        refresh_gallery()
                    elif kind == "fatal":
                        self._alert(payload.get("message") or "The clip editor could not open.")
                    elif kind == "exited":
                        try:
                            return_code = process.wait(timeout=2)
                        except subprocess.TimeoutExpired:
                            return_code = None
                        if return_code not in (None, 0, 2):
                            try:
                                log_handle.seek(0)
                                detail = log_handle.read()[-700:].strip()
                            except Exception:
                                detail = ""
                            self._alert(("The clip editor closed unexpectedly. " + detail)[:900])
                        if self.clip_editors.get(key) is session:
                            self.clip_editors.pop(key, None)
                        try:
                            log_handle.close()
                        except Exception:
                            pass
                        return
                self.after(80, drain)

            threading.Thread(target=read_messages, daemon=True).start()
            self.after(80, drain)
            self.status.set(f"Clip editor opened for {clip_path.name}.")

        def _alert(self, msg, kind="error"):
            dark_dialog(self, APP_NAME, msg, kind)

        # ---------- actions ----------
        def _paste(self):
            try:
                self.url.set(self.clipboard_get().strip())
            except tk.TclError:
                pass

        def _copy(self):
            content = self.text.get("1.0", "end").strip()
            if content:
                self.clipboard_clear()
                self.clipboard_append(content)
                self.status.set("Transcript copied to clipboard.")

        def _save_as(self):
            content = self.text.get("1.0", "end").strip()
            if not content:
                return
            p = filedialog.asksaveasfilename(
                defaultextension=".txt",
                initialfile=safe_name(self.last_title) + ".txt",
                filetypes=[("Text", "*.txt")],
            )
            if p:
                Path(p).write_text(content, encoding="utf-8")
                self.status.set(f"Saved: {p}")

        def _open_folder(self):
            OUT_DIR.mkdir(parents=True, exist_ok=True)
            os.startfile(str(OUT_DIR))

        def _cancel(self):
            if self._busy():
                self.cancelled = True
                self.status.set("Cancelling...")
                kill_process_tree(self.proc)

        def _close(self):
            try:
                if self._busy():
                    kill_process_tree(self.proc)
            except Exception:
                pass
            self.destroy()
            os._exit(0)

        def _update_components(self, done=None):
            if self._busy():
                return
            self._set_busy(True)
            self.cancel_btn.set_state(False)
            self.status.set("Updating yt-dlp (keeps YouTube downloads working)...")

            def run():
                try:
                    subprocess.run(
                        [sys.executable, "-m", "pip", "install", "-U", "yt-dlp[default]"],
                        check=True,
                        capture_output=True,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                    self.q.put(
                        ("idle", "Components updated. Restart the app to use the new version.")
                    )
                except Exception as ex:
                    self.q.put(("idle", f"Update failed: {ex}"))
                if done:
                    self.q.put(("ui_call", done))

            threading.Thread(target=run, daemon=True).start()

        def start(self):
            if self._busy():
                return
            url = self.url.get().strip()
            if not YT_RE.match(url):
                self.status.set("Paste a valid YouTube link (youtube.com or youtu.be).")
                self.entry.focus_set()
                return
            if self.make_clips.get() and jobs.uses_chatgpt("clips") and not self._spending_ok():
                return
            self.cancel.clear()
            self.text.delete("1.0", "end")
            self._refresh_empty()
            self.meta.config(text="")
            self.bar.set(0, instant=True)
            self.pct.config(text="")
            self.steps.set(0)
            self._set_busy(True)
            lang = LANGUAGES[self.lang.get()]
            task = TASKS[self.task.get()]
            clip_options = {
                "make_clips": self.make_clips.get(),
                "allow_longer": self.allow_longer_clips.get(),
            }
            self.finished = False
            self.cancelled = False
            try:
                self._spawn(url, lang, task, clip_options)
            except Exception as ex:
                self.q.put(("error", f"Could not start the transcription engine: {ex}"))

        # ---------- background work (separate process) ----------
        def _busy(self):
            return self.proc is not None and self.proc.poll() is None

        def _spawn(self, url, lang, task, clip_options):
            job = json.dumps({"url": url, "lang": lang, "task": task, **clip_options})
            self._spawn_worker(["--worker", job])

        def _spawn_worker(self, worker_args):
            APP_DIR.mkdir(parents=True, exist_ok=True)
            py = Path(sys.executable)
            exe = py.with_name("python.exe")
            exe = str(exe if exe.exists() else py)
            log = open(APP_DIR / "last_run.log", "w", encoding="utf-8")
            try:
                self.proc = subprocess.Popen(
                    [exe, str(PROJECT_DIR / "mwn_marketing_ai.py"), *worker_args],
                    stdout=subprocess.PIPE,
                    stderr=log,
                    stdin=subprocess.DEVNULL,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            finally:
                log.close()
            threading.Thread(target=self._reader, args=(self.proc,), daemon=True).start()

        def _reader(self, proc):
            try:
                for line in proc.stdout:
                    line = line.strip()
                    if not line.startswith("{"):
                        continue
                    try:
                        m = json.loads(line)
                        self.q.put((m["k"], m.get("v")))
                    except Exception:
                        continue
            finally:
                try:
                    rc = proc.wait()
                except Exception:
                    rc = -1
                self.q.put(("exit", rc))

        def _crash_message(self, rc):
            tail = ""
            try:
                tail = (
                    (APP_DIR / "last_run.log")
                    .read_text(encoding="utf-8", errors="replace")
                    .strip()[-350:]
                )
            except Exception:
                pass
            msg = (
                f"The transcription engine stopped unexpectedly (code {rc}). "
                "This usually means the computer ran out of memory - close other programs and try again."
            )
            if tail:
                msg += f"\n\nDetails:\n{tail}"
            return msg

        # ---------- queue pump (UI thread) ----------
        def _pump(self):
            # Keep each UI callback bounded so a busy worker cannot starve Tk's
            # event loop and make Windows mark the window as not responding.
            for _ in range(100):
                try:
                    kind, val = self.q.get_nowait()
                    if kind in ("done", "idle", "error", "clip_job_done", "clip_job_error"):
                        self.finished = True
                    if kind == "status":
                        self.status.set(val)
                        self._update_clip_job_view(status=val)
                    elif kind == "bar":
                        self.bar.set(val)
                        self.pct.config(text=f"{val:.0f}%" if val > 0 else "")
                        self._update_clip_job_view(bar=val)
                    elif kind == "ui_call":
                        val()
                    elif kind == "project_saved":
                        self._show_projects(select=False)
                    elif kind == "clip_job_done":
                        count = int(val.get("clips") or 0)
                        total = int(val.get("total_clips") or count)
                        kept = total - count
                        if count and kept:
                            done = (
                                f"{count} new clip{'s' if count != 1 else ''} added · "
                                f"{total} clips in this project."
                            )
                        elif count:
                            done = f"Clips ready: {count} clip{'s' if count != 1 else ''}."
                        elif kept:
                            done = (
                                f"No new clips this time. All {kept} existing clips were kept. "
                                "See the studio for details."
                            )
                        else:
                            done = "No clips were created. See the studio for details."
                        self._finish_clip_job(done)
                    elif kind == "clip_job_error":
                        self._finish_clip_job("Clip creation failed.")
                        self._alert(val.get("message") or "Clip creation failed.", "error")
                    elif kind == "phase":
                        self.steps.set(val)
                    elif kind == "append":
                        self.text.insert("end", val)
                        self.text.see("end")
                        # Avoid rescanning the entire transcript for each update.
                        self.empty.place_forget()
                    elif kind == "title":
                        self.last_title = val
                        self.title(f"{APP_NAME}  -  {val}")
                        self.meta.config(text=val if len(val) <= 70 else val[:67] + "...")
                    elif kind == "clear":
                        self.text.delete("1.0", "end")
                        self._refresh_empty()
                        self.bar.set(0, instant=True)
                        for button in (
                            self.open_folder_btn,
                            self.save_as_btn,
                            self.copy_transcript_btn,
                        ):
                            button.set_state(False)
                    elif kind == "device":
                        self.chip_dev.set(val, OK if "GPU" in val else WARN)
                    elif kind == "model":
                        self._model_chip()
                    elif kind == "exit":
                        self.chip_dev.set("Memory freed", DIM)
                        if not self.finished and self.clip_job_project:
                            self._finish_clip_job(
                                "Clip creation cancelled."
                                if self.cancelled
                                else "Clip creation stopped unexpectedly."
                            )
                            if not self.cancelled:
                                self._alert(self._crash_message(val), "error")
                        elif not self.finished:
                            if self.cancelled:
                                self.q.put(("idle", "Cancelled."))
                            else:
                                self.q.put(("error", self._crash_message(val)))
                    elif kind == "done":
                        self.text.delete("1.0", "end")
                        self.text.insert("1.0", val["body"])
                        self._refresh_empty()
                        words = len(val["body"].split())
                        t = val["title"]
                        t = t if len(t) <= 50 else t[:47] + "..."
                        self.meta.config(text=f"{t}  \u00b7  {words:,} words")
                        self.bar.set(100)
                        self.pct.config(text="100%")
                        self.steps.set(4)
                        self.status.set(f"Done. Saved to: {val['folder']}")
                        self.last_txt = val["txt"]
                        for button in (
                            self.open_folder_btn,
                            self.save_as_btn,
                            self.copy_transcript_btn,
                        ):
                            button.set_state(True)
                        self._set_busy(False)
                        project_dir = val.get("project_dir")
                        if project_dir and not val.get("has_clips"):
                            # Transcription only: load its project into the
                            # studio (without switching tabs) so clips can be
                            # created from it.
                            self._open_project({"_dir": project_dir}, select=False)
                            self.status.set(
                                f"Done. Saved as a project; open {STUDIO_NAME} to create clips."
                            )
                        self._show_projects(select=False)
                    elif kind == "clips_ready":
                        self._show_clips(val)
                    elif kind == "clip_posts_ready":
                        self._update_clip_posts(val)
                    elif kind == "idle":
                        self.status.set(val)
                        self.bar.set(0, instant=True)
                        self.pct.config(text="")
                        self.steps.set(0)
                        self._set_busy(False)
                    elif kind == "error":
                        self.status.set("Failed.")
                        self.bar.set(0, instant=True)
                        self.pct.config(text="")
                        self.steps.set(0)
                        self._set_busy(False)
                        self._alert(val, "error")
                except queue.Empty:
                    break
            self.after(50, self._pump)

    try:
        app = App(restore)
    except Exception:
        # Close the half-built window so a retry does not leave it on screen.
        partial = getattr(tk, "_default_root", None)
        if partial is not None:
            try:
                partial.destroy()
            except tk.TclError:
                pass
        raise
    app.mainloop()
    return getattr(app, "restart_state", None)
