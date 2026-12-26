"""The Uploads tab: choose the clips to upload next and mark the uploaded ones (2.15.0).

``uploads.py`` keeps the marks. Nothing is posted from here: a clip is
published on its project's page, or by the user in the Instagram app.
"""

from __future__ import annotations

import webbrowser
from pathlib import Path
from types import SimpleNamespace

from . import uploads
from .controls import shorten
from .utilities import clean_post_text

VIEWS = (("queue", "Up next"), ("choose", "Choose clips"), ("uploaded", "Uploaded"))
CLIPS_AT_ONCE = 18
COVER = (160, 284)  # 9:16
EMPTY = {
    "queue": ("Nothing in your queue yet", "Press Choose clips and add the ones you want to upload."),
    "choose": ("No clips to choose", "Every clip is in your queue or uploaded. New clips appear here."),
    "uploaded": ("Nothing marked as uploaded", "Clips you publish or mark as uploaded are listed here."),
}


def lines(text, measure, width, most=3):
    """``text`` on at most ``most`` lines of ``width``; what is left over ends in "…"."""
    words, made = str(text).split(), []
    while words and len(made) < most:
        line = words.pop(0)
        while words and measure(f"{line} {words[0]}") <= width:
            line += f" {words.pop(0)}"
        made.append(line)
    if words:
        made[-1] += f" {words[0]}…"
    return "\n".join(shorten(line, measure, width) for line in made)


class UploadsPage:
    def __init__(self, window, page, kit: SimpleNamespace, actions: SimpleNamespace):
        self.window, self.page, self.kit, self.actions = window, page, kit, actions
        self.view, self.found, self.limit = "queue", [], CLIPS_AT_ONCE
        self.projects: dict[str, dict] = {}
        self.cards, self.across = {}, 0
        self.cover_size = tuple(kit.px(side) for side in COVER)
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
            room = canvas.winfo_width() // (self.cover_size[0] + k.px(24 + 12))
            if self.cards and max(1, room) != self.across:
                self._place_cards()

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
        self.view, self.limit = name, CLIPS_AT_ONCE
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
        self.limit = CLIPS_AT_ONCE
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
                title, text = "No clip matches", "Search by project, reel number or the clip's first words."
            outer, box = k.card(self.area)
            outer.pack(fill="x", padx=(0, k.px(8)))
            tk.Label(box, text=title, bg=k.SURF, fg=k.FG, font=(k.SEMI, 13)).pack(anchor="w")
            tk.Label(box, text=text, bg=k.SURF, fg=k.MUTED, font=(k.SANS, 10)).pack(
                anchor="w", pady=(k.px(4), 0)
            )
        self.cards = {}
        self.shelf = tk.Frame(self.area, bg=k.BG)
        self.shelf.pack(anchor="w")
        pictures = [
            self._card(number, item, len(items)) for number, item in enumerate(items[: self.limit])
        ]
        self._place_cards()
        if len(items) > self.limit:
            k.Btn(
                self.area, f"Show more ({len(items) - self.limit})", self._more, "secondary",
                height=34, parent_bg=k.BG,
            ).pack(pady=k.px(8))  # fmt: skip
        self.actions.pictures(pictures, self.cover_size)
        self._bind_wheel(self.area)
        self.area.update_idletasks()
        self.canvas.yview_moveto(place if keep_place else 0.0)

    def _more(self):
        self.limit += CLIPS_AT_ONCE
        self._draw(keep_place=True)

    def _place_cards(self):
        """As many covers beside each other as the window has room for."""
        across = max(1, self.canvas.winfo_width() // (self.cover_size[0] + self.kit.px(24 + 12)))
        self.across = across
        for place, card in enumerate(self.cards.values()):
            card.grid(
                row=place // across, column=place % across, sticky="n",
                padx=(0, self.kit.px(12)), pady=(0, self.kit.px(12)),
            )  # fmt: skip

    def _card(self, number, item, count):
        """A clip's cover, its reel number and its project: no titles (2.15.1)."""
        k, tk = self.kit, self.kit.tk
        card = self.cards[id(item)] = k.ttk.Frame(self.shelf, style="Card.TFrame")
        inside = tk.Frame(card, bg=k.SURF)
        inside.pack(padx=k.px(12), pady=k.px(12))
        blank = self.actions.blank(self.cover_size)
        cover = tk.Label(inside, image=blank, bg=k.SURF, bd=0, cursor="hand2")
        cover.image = blank
        cover.pack()
        cover.bind("<Button-1>", lambda _event: self._play(item))
        k.ui.tooltip(cover, "Play clip")
        line = tk.Frame(inside, bg=k.SURF, height=k.px(30))
        line.pack(fill="x", pady=(k.px(8), 0))
        line.pack_propagate(False)
        name = tk.Label(
            line, text=item.name.replace("Instagram ", ""), bg=k.SURF, fg=k.FG, font=(k.SEMI, 11)
        )
        if self.view == "queue":
            colors = k.T["badge_bg"], k.T["badge_fg"]
            k.ui.tag(line, str(number + 1), *colors).pack(side="left", padx=(0, k.px(7)))
            for sign, step, possible in (("▸", 1, number < count - 1), ("◂", -1, number > 0)):
                k.Btn(
                    line, sign, lambda step=step: self._change(
                        uploads.move, self.found, item, number + step
                    ), "ghost", padx=5, height=28, enabled=possible,
                ).pack(side="right")  # fmt: skip
        name.pack(side="left")
        project = tk.Label(
            inside, bg=k.SURF, fg=k.MUTED, font=(k.SANS, 9), justify="left", anchor="nw", height=3
        )
        project.configure(
            text=lines(item.project, k.tkfont.Font(font=project["font"]).measure, self.cover_size[0])
        )
        project.pack(fill="x", pady=(k.px(2), k.px(8)))
        k.ui.tooltip(project, item.project)
        buttons = tk.Frame(inside, bg=k.SURF)
        buttons.pack(fill="x")
        self._buttons(buttons, item, number)
        return cover, item.clip

    def _buttons(self, parent, item, number):
        k, change = self.kit, self._change

        def button(text, command, style="soft", side="left"):
            made = k.Btn(parent, text, command, style, padx=12, height=32)
            made.pack(side=side)
            return made

        menu = [("Play clip", lambda: self._play(item)), ("Open its project", lambda: self._open(item))]
        if clean_post_text(item.clip.get("post_text") or ""):
            menu.append(("Copy post text", lambda: self._copy(item)))
        if self.view == "queue":
            button("Mark uploaded", lambda: change(uploads.mark_uploaded, item))
            menu += [None]
            if number:
                menu.append(("Move to the front", lambda: change(uploads.move, self.found, item, 0)))
            menu.append(("Remove from queue", lambda: change(uploads.leave_queue, item)))
        elif self.view == "choose":
            button("Add to queue", lambda: change(uploads.add_to_queue, self.found, item))
            menu += [None, ("Mark as uploaded", lambda: change(uploads.mark_uploaded, item))]
        else:
            link = str(item.clip.get("instagram_permalink") or "")
            if link.startswith("https://"):
                menu.append(("Open on Instagram", lambda: webbrowser.open(link)))
            menu += [
                None,
                ("Put back in the queue", lambda: change(uploads.add_to_queue, self.found, item)),
                ("Mark as not uploaded", lambda: change(uploads.unmark, item)),
            ]
        # Next to another button there is only room for the arrow.
        alone = self.view == "uploaded"
        more = button("More ▾" if alone else "▾", lambda: None, "ghost", "left" if alone else "right")
        more.cmd = lambda: k.ui.menu(more, menu)
        k.ui.tooltip(more, "" if alone else "More")

    # ---------- what the buttons do ----------
    def _change(self, action, *arguments):
        try:
            action(*arguments)
        except (OSError, ValueError) as exc:
            self.kit.alert(f"The change could not be saved: {exc}")
            self.read()
        else:
            # Outside the queue the clip only leaves the list: the others move
            # up without being drawn again.
            card = self.cards.get(id(arguments[-1]))
            if self.view != "queue" and card and len(self.cards) > 5:
                card.destroy()
                del self.cards[id(arguments[-1])]
                self._place_cards()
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
