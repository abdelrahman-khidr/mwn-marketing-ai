"""The Uploads tab: choose the clips to upload next and mark the uploaded ones (2.15.0).

``uploads.py`` keeps the marks. Nothing is posted from here: a clip is
published on its project's page, or by the user in the Instagram app.
"""

from __future__ import annotations

import webbrowser
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from . import uploads
from .utilities import clean_post_text

VIEWS = (("queue", "Up next"), ("choose", "Choose clips"), ("uploaded", "Uploaded"))
ROWS_AT_ONCE = 15
EMPTY = {
    "queue": ("Nothing in your queue yet", "Press Choose clips and add the ones you want to upload."),
    "choose": ("No clips to choose", "Every clip is in your queue or uploaded. New clips appear here."),
    "uploaded": ("Nothing marked as uploaded", "Clips you publish or mark as uploaded are listed here."),
}


class UploadsPage:
    def __init__(self, window, page, kit: SimpleNamespace, actions: SimpleNamespace):
        self.window, self.page, self.kit, self.actions = window, page, kit, actions
        self.view, self.found, self.limit = "queue", [], ROWS_AT_ONCE
        self.projects: dict[str, dict] = {}
        self._typing = None
        self._build()

    def _build(self):
        k, tk = self.kit, self.kit.tk
        self.head, _ = k.section_header(
            self.page, "Uploads", "Line up the clips to upload next and tick off the ones you posted."
        )
        bar = tk.Frame(self.page, bg=k.BG)
        bar.pack(fill="x", padx=k.px(26), pady=(0, k.px(10)))
        tabs, self.tabs = k.ui.segments(bar, VIEWS, self.view, self.open_view)
        tabs.pack(side="left")
        self.search_box, self.search = k.ui.field(bar, pad=6, width=26)
        self.search_hint = tk.Label(bar, text="Search", bg=k.BG, fg=k.MUTED, font=(k.SANS, 9))
        self.search.bind("<KeyRelease>", self._typed)
        shell = tk.Frame(self.page, bg=k.BG)
        shell.pack(fill="both", expand=True, padx=(k.px(26), k.px(10)), pady=(0, k.px(10)))
        canvas = self.canvas = tk.Canvas(shell, bg=k.BG, highlightthickness=0, width=10, height=10)
        scroll = k.ttk.Scrollbar(
            shell, orient="vertical", command=canvas.yview, style="Dark.Vertical.TScrollbar"
        )
        canvas.configure(yscrollcommand=scroll.set, yscrollincrement=k.px(16))
        scroll.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        area = self.area = tk.Frame(canvas, bg=k.BG)
        inside = canvas.create_window((0, 0), window=area, anchor="nw")

        def fit(_event=None):
            canvas.itemconfigure(inside, width=canvas.winfo_width())
            height = max(area.winfo_reqheight(), canvas.winfo_height())
            canvas.configure(scrollregion=(0, 0, canvas.winfo_width(), height))

        canvas.bind("<Configure>", fit)
        area.bind("<Configure>", fit)
        canvas.bind("<MouseWheel>", self._wheel)

    # ---------- what is shown ----------
    def shown(self):
        """The tab was opened: clips may have been made, edited or deleted."""
        self.read()
        self._draw()

    def read(self):
        projects = self.actions.projects()
        self.projects = {project["_dir"]: project for project in projects}
        self.found = uploads.entries(projects)
        self._count()

    def set_mark(self, project_dir, clip_path, mark, on):
        """A toggle on a clip in the Studio was pressed."""
        self.read()
        item = uploads.find(self.found, project_dir, clip_path)
        if item is None:
            raise ValueError("This clip is no longer in its project.")
        uploads.set_mark(self.found, item, mark, on)
        self._count()

    def _count(self):
        waiting = len(uploads.queue(self.found))
        numbers = {"queue": waiting, "uploaded": len(uploads.uploaded(self.found))}
        for name, label in VIEWS:
            number = numbers.get(name)
            text = f"{label} · {number}" if number else label
            if self.tabs[name].label != text:
                self.tabs[name].set_text(text)
        self.actions.count(waiting)

    def open_view(self, name):
        self.view, self.limit = name, ROWS_AT_ONCE
        for key, button in self.tabs.items():
            button.style = "seg_on" if key == name else "seg"
            button._draw()
        if name == "choose":
            self.search_box.pack(side="right")
            self.search_hint.pack(side="right", padx=(0, self.kit.px(8)))
        else:
            self.search_box.pack_forget()
            self.search_hint.pack_forget()
        self._draw()

    def _typed(self, _event=None):
        if self._typing:
            self.window.after_cancel(self._typing)
        self.limit = ROWS_AT_ONCE
        self._typing = self.window.after(250, self._draw)

    def _items(self):
        if self.view == "queue":
            return uploads.queue(self.found)
        if self.view == "uploaded":
            return uploads.uploaded(self.found)
        return uploads.to_choose(self.found, self.search.get())

    def _draw(self, keep_place=False):
        k, tk = self.kit, self.kit.tk
        self._typing = None
        place = self.canvas.yview()[0]
        for child in self.area.winfo_children():
            child.destroy()
        items = self._items()
        if not items:
            title, text = EMPTY[self.view]
            if self.view == "choose" and self.search.get().strip():
                title, text = "No clip matches", "Search by talk, reel number or first words."
            outer, box = k.card(self.area)
            outer.pack(fill="x", padx=(0, k.px(8)))
            tk.Label(box, text=title, bg=k.SURF, fg=k.FG, font=(k.SEMI, 13)).pack(anchor="w")
            tk.Label(box, text=text, bg=k.SURF, fg=k.MUTED, font=(k.SANS, 10)).pack(
                anchor="w", pady=(k.px(4), 0)
            )
        pictures, self.rows = [], {}
        for number, item in enumerate(items[: self.limit]):
            pictures.append(self._row(number, item, len(items)))
        self.more = None
        if len(items) > self.limit:
            self.more = k.Btn(
                self.area, f"Show more ({len(items) - self.limit})", self._more, "secondary",
                height=34, parent_bg=k.BG,
            )  # fmt: skip
            self.more.pack(pady=k.px(8))
        self.actions.pictures(pictures)
        self._bind_wheel(self.area)
        self.area.update_idletasks()
        self.canvas.yview_moveto(place if keep_place else 0.0)

    def _more(self):
        self.limit += ROWS_AT_ONCE
        self._draw(keep_place=True)

    @staticmethod
    def _title(item):
        """The clip's first words. They were saved cut at 90 letters, often inside a word."""
        title = str(item.clip.get("title") or item.name)
        return title.rsplit(" ", 1)[0] + "…" if len(title) >= 89 and " " in title else title

    def _about(self, item):
        clip = item.clip
        parts = [item.name.replace("Instagram ", ""), f"{int(clip.get('duration') or 0)} sec"]
        if clip.get("score") is not None:
            parts.append(f"AI score {int(clip['score'])}%")
        if self.view == "uploaded":
            try:
                day = datetime.fromisoformat(uploads.when_uploaded(clip))
                parts.append(f"uploaded {day.day} {day:%b %Y}")
            except ValueError:
                pass
        elif not clean_post_text(clip.get("post_text") or ""):
            parts.append("no post text yet")
        if not Path(clip["path"]).is_file():
            parts.append("video file missing")
        return " · ".join(parts)

    def _row(self, number, item, count):
        k, tk, clip = self.kit, self.kit.tk, item.clip
        row = k.ttk.Frame(self.area, style="Card.TFrame")
        row.pack(fill="x", padx=(0, k.px(8)), pady=(0, k.px(8)))
        self.rows[id(item)] = row
        if self.view == "queue":
            tk.Label(
                row, text=str(number + 1), bg=k.SURF, fg=k.MUTED, font=(k.SEMI, 12), width=3
            ).pack(side="left", padx=(k.px(8), 0))
        blank = self.actions.blank()
        picture = tk.Label(row, image=blank, bg=k.SURF, bd=0, cursor="hand2")
        picture.image = blank
        picture.pack(side="left", padx=(k.px(4 if self.view == "queue" else 14), 0), pady=k.px(8))
        buttons = tk.Frame(row, bg=k.SURF)
        buttons.pack(side="right", padx=k.px(12))
        words = tk.Frame(row, bg=k.SURF)
        words.pack(side="left", fill="x", expand=True, padx=k.px(14))
        title = k.ui.OneLine(
            words, self._title(item), size=11, family=k.SEMI, fg=k.FG
        )
        title.pack(fill="x")
        k.ui.OneLine(words, self._about(item)).pack(fill="x", pady=(k.px(2), 0))
        k.ui.OneLine(words, item.project, fg=k.DIM).pack(fill="x", pady=(k.px(1), 0))
        play = lambda _event=None, i=item: self._play(i)  # noqa: E731
        for part in (picture, title):
            part.bind("<Button-1>", play)
        title.configure(cursor="hand2")
        self._buttons(buttons, item, number, count)
        return picture, {"clips": [clip], "_dir": item.project_dir}

    def _buttons(self, parent, item, number, count):
        k = self.kit

        def button(text, command, style="ghost", padx=12, enabled=True):
            made = k.Btn(parent, text, command, style, padx=padx, height=34, enabled=enabled)
            made.pack(side="left", padx=(0, k.px(4)))
            return made

        change = self._change
        menu = [("Play clip", lambda: self._play(item)), ("Open its project", lambda: self._open(item))]
        if clean_post_text(item.clip.get("post_text") or ""):
            menu.append(("Copy post text", lambda: self._copy(item)))
        if self.view == "queue":
            button("▴", lambda: change(uploads.move, self.found, item, number - 1), padx=8, enabled=number > 0)
            button("▾", lambda: change(uploads.move, self.found, item, number + 1), padx=8, enabled=number < count - 1)
            button("Mark uploaded", lambda: change(uploads.mark_uploaded, item), "soft", 14)
            menu += [None]
            if number:
                menu.append(("Move to the top", lambda: change(uploads.move, self.found, item, 0)))
            menu.append(("Remove from queue", lambda: change(uploads.leave_queue, item)))
        elif self.view == "choose":
            button("Add to queue", lambda: change(uploads.add_to_queue, self.found, item), "soft", 14)
            menu += [None, ("Mark as uploaded", lambda: change(uploads.mark_uploaded, item))]
        else:
            link = str(item.clip.get("instagram_permalink") or "")
            if link.startswith("https://"):
                button("Open on Instagram", lambda: webbrowser.open(link))
            menu += [
                None,
                ("Put back in the queue", lambda: change(uploads.add_to_queue, self.found, item)),
                ("Mark as not uploaded", lambda: change(uploads.unmark, item)),
            ]
        more = button("More", lambda: None)
        more.cmd = lambda: k.ui.menu(more, menu)

    # ---------- what the buttons do ----------
    def _change(self, action, *arguments):
        try:
            action(*arguments)
        except (OSError, ValueError) as exc:
            self.kit.alert(f"The change could not be saved: {exc}")
            self.read()
        else:
            # Outside the queue the clip only leaves the list: the others stay
            # where they are, so a next one can be pressed at once.
            row = self.rows.get(id(arguments[-1]))
            if self.view != "queue" and row and len(self.rows) > 5:
                row.destroy()
                del self.rows[id(arguments[-1])]
                self._count()
                return
        self._count()
        self._draw(keep_place=True)

    def _play(self, item):
        if Path(item.clip["path"]).is_file():
            self.actions.play(item.clip["path"])
        else:
            self.kit.alert("This clip's video file is missing.", "warn")

    def _open(self, item):
        self.actions.open_project(self.projects[item.project_dir])

    def _copy(self, item):
        self.window.clipboard_clear()
        self.window.clipboard_append(clean_post_text(item.clip["post_text"]))
        self.actions.say("Post text copied.")

    # ---------- scrolling ----------
    def _wheel(self, event):
        if self.canvas.yview() != (0.0, 1.0):
            self.canvas.yview_scroll(int(-event.delta / 120) * 3, "units")
        return "break"

    def _bind_wheel(self, widget):
        widget.bind("<MouseWheel>", self._wheel)
        for child in widget.winfo_children():
            self._bind_wheel(child)
