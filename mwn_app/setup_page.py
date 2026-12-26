"""The Setup tab: connected services, nasheeds, what runs what, spending, health (2.9.53).

Kept out of ``ui.py`` on purpose. ``ui.py`` passes its widgets and colours in
``kit`` and a few actions in ``actions``; everything about keys, tests and
checks lives in ``keys.py``, ``connections.py`` and ``health.py``. The job choices
and the spending view are in ``setup_jobs.py``, the nasheeds in ``setup_nasheeds.py``.
"""

from __future__ import annotations

import subprocess
import threading
import webbrowser
from types import SimpleNamespace

from . import connections, health, keys
from .config import APP_NAME, PROJECT_DIR
from .progress import Progress
from .setup_jobs import JobsSection, SpendingSection
from .setup_nasheeds import NasheedsSection

TWO_COLUMNS_FROM = 900  # logical px


class SetupPage:
    """``actions``: busy() -> bool, update(done), repair(), call(fn) (runs fn on
    the window's thread), auto_nasheed (the Create page's switch) and
    save_auto_nasheed()."""

    def __init__(self, window, page, kit: SimpleNamespace, actions: SimpleNamespace):
        self.window, self.page, self.kit, self.actions = window, page, kit, actions
        self.checks: list[health.Check] | None = None
        self.downloader: health.Check | None = None  # what the last update found
        self.checking = False
        self.updating = False
        self.testing: set[str] = set()
        self.cards: dict[str, SimpleNamespace] = {}
        self.columns = 0
        self._build()

    # ---------- layout ----------
    def _build(self):
        k, tk = self.kit, self.kit.tk
        head, _ = k.section_header(
            self.page,
            "Setup",
            "Connect services, manage nasheeds, choose what does each job, and see what it costs.",
        )
        self.overall = k.Chip(head)
        self.overall.pack(side="right")

        nav = tk.Frame(self.page, bg=k.BG)
        nav.pack(fill="x", padx=k.px(26), pady=(k.px(2), 0))
        self.tab = ""
        names = (("general", "General"), ("nasheeds", "Nasheeds"))
        row, buttons = k.ui.segments(nav, names, "general", self.open_tab, height=30)
        row.pack(side="left")
        self.tabs = {
            name: SimpleNamespace(button=buttons[name], page=tk.Frame(self.page, bg=k.BG))
            for name, _label in names
        }
        shell = self.tabs["general"].page
        self.canvas = tk.Canvas(shell, bg=k.BG, highlightthickness=0)
        bar = k.ttk.Scrollbar(
            shell, orient="vertical", command=self.canvas.yview, style="Dark.Vertical.TScrollbar"
        )
        self.canvas.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.area = tk.Frame(self.canvas, bg=k.BG)
        self.area_id = self.canvas.create_window((0, 0), window=self.area, anchor="nw")
        self.canvas.bind("<Configure>", self._resize)
        self.area.bind("<Configure>", lambda _event: self._sync_scroll())

        self._heading(
            "Connections",
            "All optional. Keys are kept in Windows' own secure storage, not in the app's folder. "
            "Test is free.",
        )
        self.grid = tk.Frame(self.area, bg=k.BG)
        self.grid.pack(fill="x", padx=(0, k.px(12)))
        for item in connections.SERVICES:
            self._card(item)
        self.jobs = JobsSection(self)
        self.spending = SpendingSection(self)
        row = self._heading("Health check", "Everything the app needs on this PC.")
        self.again = k.Btn(
            row, "Check again", self.check, "secondary", padx=14, height=32, parent_bg=k.BG
        )
        self.again.pack(side="right")
        self.health_card, self.health_box = k.card(self.area, pad_y=8)
        self.health_card.pack(fill="x", padx=(0, k.px(12)), pady=(0, k.px(12)))
        self._draw_health()
        self._bind_wheel(self.area)
        self.canvas.bind("<MouseWheel>", self._wheel)
        self.nasheeds = NasheedsSection(self, self.tabs["nasheeds"].page)
        self.open_tab("general")
        self.refresh()

    def open_tab(self, name):
        """Show "general" or "nasheeds"."""
        if name == self.tab:
            return
        self.tab = name
        self.nasheeds.stop()
        for key, tab in self.tabs.items():
            tab.button.style = "seg_on" if key == name else "seg"
            tab.button._draw()
            if key == name:
                tab.page.pack(
                    fill="both", expand=True, padx=self.kit.px(26),
                    pady=(self.kit.px(6), self.kit.px(14)),
                )  # fmt: skip
            else:
                tab.page.pack_forget()

    def _heading(self, title, text):
        k, tk = self.kit, self.kit.tk
        row = tk.Frame(self.area, bg=k.BG)
        row.pack(fill="x", padx=(0, k.px(12)), pady=(k.px(10), k.px(8)))
        tk.Label(row, text=title, bg=k.BG, fg=k.FG, font=(k.SEMI, 13)).pack(side="left")
        tk.Label(row, text=text, bg=k.BG, fg=k.MUTED, font=(k.SANS, 9)).pack(
            side="left", padx=(k.px(12), 0), pady=(k.px(4), 0)
        )
        return row

    def _wheel(self, event):
        if self.canvas.yview() != (0.0, 1.0):
            self.canvas.yview_scroll(int(-event.delta / 120) * 3, "units")
        return "break"

    def _bind_wheel(self, widget):
        widget.bind("<MouseWheel>", self._wheel)
        for child in widget.winfo_children():
            self._bind_wheel(child)

    def _sync_scroll(self):
        height = max(self.area.winfo_reqheight(), self.canvas.winfo_height(), 1)
        self.canvas.configure(
            scrollregion=(0, 0, self.canvas.winfo_width(), height), yscrollincrement=self.kit.px(16)
        )

    def _resize(self, event):
        self.canvas.itemconfigure(self.area_id, width=event.width)
        columns = 2 if event.width >= self.kit.px(TWO_COLUMNS_FROM) else 1
        if columns != self.columns:
            self.columns = columns
            for index in range(2):
                self.grid.columnconfigure(
                    index,
                    weight=1 if index < columns else 0,
                    uniform="cards" if columns == 2 else "",
                )
            for index, card in enumerate(self.cards.values()):
                right = columns == 2 and index % 2 == 0
                card.outer.grid(
                    row=index // columns,
                    column=index % columns,
                    sticky="nsew",
                    padx=(0, self.kit.px(12) if right else 0),
                    pady=(0, self.kit.px(12)),
                )
        width = event.width // columns - self.kit.px(80)
        for card in self.cards.values():
            for label in card.wrapped:
                label.configure(wraplength=max(self.kit.px(240), width))
        self._sync_scroll()

    def _card(self, item: connections.Service):
        k, tk = self.kit, self.kit.tk
        outer, inner = k.card(self.grid, pad_y=14)
        top = tk.Frame(inner, bg=k.SURF)
        top.pack(fill="x")
        tk.Label(top, text=item.title, bg=k.SURF, fg=k.FG, font=(k.SEMI, 12)).pack(side="left")
        chip = k.Chip(top, parent_bg=k.SURF)
        chip.pack(side="right")

        def line(text, color, pady):
            label = tk.Label(
                inner, text=text, bg=k.SURF, fg=color, font=(k.SANS, 9), justify="left", anchor="w"
            )
            label.pack(fill="x", pady=pady)
            return label

        wrapped = [
            line(item.used_for, k.FG, (k.px(4), 0)),
            line(item.without, k.MUTED, (k.px(4), 0)),
            line(item.cost, k.MUTED, (k.px(4), 0)),
        ]
        buttons = tk.Frame(inner, bg=k.SURF)
        buttons.pack(side="bottom", fill="x", pady=(k.px(10), 0))
        detail = line("", k.FG, (k.px(8), 0))
        wrapped.append(detail)

        def button(text, command, style):
            made = k.Btn(buttons, text, command, style, padx=14, height=32, parent_bg=k.SURF)
            made.pack(side="left", padx=(0, k.px(8)))
            return made

        self.cards[item.id] = SimpleNamespace(
            outer=outer,
            chip=chip,
            detail=detail,
            wrapped=wrapped,
            key=button("Add key", lambda: self.edit(item.id), "secondary"),
            test=button("Test", lambda: self.test(item.id), "secondary"),
            remove=button("Remove", lambda: self.remove(item.id), "ghost"),
        )

    # ---------- connections ----------
    def refresh(self):
        """Redraw every card from the keys in use. Nothing is sent."""
        k = self.kit
        colors = {"ok": k.OK, "warn": k.WARN, "bad": k.ERR, "new": k.WARN, "off": k.DIM}
        for item in connections.SERVICES:
            card = self.cards[item.id]
            state = connections.status(item.id)
            busy = item.id in self.testing
            in_app = any(keys.source(name) == "app" for name in item.names)
            in_windows = any(keys.source(name) == "windows" for name in item.names)
            if not busy:  # while testing, the chip shows the percentage
                card.chip.set(state.label, colors[state.state])
            detail = state.detail
            if in_windows and state.state != "off":
                detail += " This key is set in Windows; one you add here is used instead."
            card.detail.configure(text=detail.strip())
            card.key.set_text("Add key" if state.state == "off" else "Change key")
            card.key.style = (
                "primary" if state.state == "off" and item.id == "openai" else "secondary"
            )
            card.key.set_state(not busy)
            ready = all(keys.value(name) for name in item.names)
            card.test.set_state(ready and not busy)
            for made, wanted in ((card.test, state.state != "off"), (card.remove, in_app)):
                if wanted and not made.winfo_manager():
                    made.pack(side="left", padx=(0, k.px(8)))
                elif not wanted:
                    made.pack_forget()
            card.remove.set_state(not busy)
        self._draw_overall()

    def _draw_overall(self):
        k = self.kit
        states = [connections.status(item.id).state for item in connections.SERVICES]
        if self.checks is None:
            if not self.checking:  # otherwise the percentage is there
                self.overall.set("Not checked yet", k.DIM)
            return
        wrong = states.count("bad") + states.count("warn")
        wrong += sum(check.state != "ok" for check in self.checks)
        serious = "bad" in states or any(check.state == "bad" for check in self.checks)
        if wrong:
            text = "1 thing needs a look" if wrong == 1 else f"{wrong} things need a look"
            self.overall.set(text, k.ERR if serious else k.WARN)
        elif "new" in states:
            self.overall.set("This PC is ready · test your keys", k.WARN)
        elif states[0] == "off":  # ChatGPT, the one most features use
            self.overall.set("This PC is ready · ChatGPT is not connected", k.DIM)
        else:
            self.overall.set("Everything works", k.OK)

    def _in_background(self, work, done):
        """Run ``work`` in a thread, then ``done(result, error)`` in the window."""

        def run():
            try:
                result, error = work(), None
            except Exception as exc:  # shown to the user, never lost
                result, error = None, f"{type(exc).__name__}"
            self.actions.call(lambda: self.page.winfo_exists() and done(result, error))

        threading.Thread(target=run, daemon=True).start()

    def _show_percent(self, progress, show, running):
        """Call ``show(percent)`` four times a second while ``running()``."""

        def tick():
            if self.page.winfo_exists() and running():
                show(progress.value())
                self.page.after(250, tick)

        tick()

    def test(self, service_id):
        keys.refresh()
        self.testing.add(service_id)
        self.refresh()

        def done(result, error):
            self.testing.discard(service_id)
            connections.remember(
                service_id,
                result or connections.Result("warn", f"The test did not finish ({error})."),
            )
            self.refresh()

        chip = self.cards[service_id].chip
        self._show_percent(
            Progress(3),
            lambda percent: chip.set(f"Testing… {percent}%", self.kit.DIM),
            lambda: service_id in self.testing,
        )
        self._in_background(lambda: connections.test(service_id), done)

    def remove(self, service_id):
        item = connections.service(service_id)
        if not self.kit.messagebox.askyesno(
            APP_NAME,
            f"Remove the {item.title} key from this app?\n\n{item.without}\n\n"
            f"The key itself keeps existing at {item.title}; delete it there if you no longer "
            "need it. If a key is also set in Windows, the app uses that one again.",
        ):
            return
        try:
            keys.remove(item.names)
        except keys.KeyProblem as exc:
            self.kit.alert(str(exc))
        connections.forget(service_id)
        self.refresh()

    def edit(self, service_id):
        """The dialog that takes a key, tests it and only then saves it."""
        k, tk = self.kit, self.kit.tk
        item = connections.service(service_id)
        d = tk.Toplevel(self.window)
        d.withdraw()
        d.title(f"Connect {item.title}")
        d.configure(bg=k.SURF)
        d.transient(self.window)
        d.resizable(False, False)
        box = tk.Frame(d, bg=k.SURF, padx=k.px(26), pady=k.px(22))
        box.pack()

        def label(text, color, font, pady=(0, 0)):
            made = tk.Label(
                box,
                text=text,
                bg=k.SURF,
                fg=color,
                font=font,
                justify="left",
                anchor="w",
                wraplength=k.px(470),
            )
            made.pack(fill="x", pady=pady)
            return made

        label(f"Connect {item.title}", k.FG, (k.SEMI, 14))
        label(item.used_for, k.MUTED, (k.SANS, 9), (k.px(2), k.px(12)))
        label(item.steps, k.FG, (k.SANS, 10), (0, k.px(10)))
        links = tk.Frame(box, bg=k.SURF)
        links.pack(fill="x", pady=(0, k.px(10)))
        k.Btn(
            links,
            item.link_label,
            lambda: webbrowser.open(item.link),
            "secondary",
            padx=14,
            height=32,
            parent_bg=k.SURF,
        ).pack(side="left")
        if item.guide:
            k.Btn(
                links,
                "Open the guide",
                lambda: subprocess.Popen(["notepad.exe", str(PROJECT_DIR / item.guide)]),
                "secondary",
                padx=14,
                height=32,
                parent_bg=k.SURF,
            ).pack(side="left", padx=(k.px(8), 0))

        entries = {}
        for field in item.fields:
            label(field.label, k.FG, (k.SEMI, 9), (k.px(6), k.px(3)))
            row = tk.Frame(box, bg=k.SURF)
            row.pack(fill="x")
            frame, entry = k.ui.field(row, show="•", width=44)
            frame.pack(side="left", fill="x", expand=True)
            entries[field.name] = entry

            def paste(target=entry):
                try:
                    text = self.window.clipboard_get().strip()
                except tk.TclError:
                    return
                target.delete(0, "end")
                target.insert(0, text)

            k.Btn(row, "Paste", paste, "secondary", padx=14, height=38, parent_bg=k.SURF).pack(
                side="left", padx=(k.px(8), 0)
            )
        shown = tk.BooleanVar(d, value=False)
        k.ui.check(
            box,
            "Show what I pasted",
            shown,
            lambda: [
                entry.configure(show="" if shown.get() else "•") for entry in entries.values()
            ],
        ).pack(anchor="w", pady=(k.px(8), 0))
        message = label("", k.MUTED, (k.SANS, 9), (k.px(8), 0))
        buttons = tk.Frame(box, bg=k.SURF)
        buttons.pack(fill="x", pady=(k.px(14), 0))
        k.Btn(buttons, "Cancel", d.destroy, "secondary", padx=14, height=36, parent_bg=k.SURF).pack(
            side="right", padx=(k.px(8), 0)
        )

        def submit(_event=None):
            if not go.enabled:
                return
            try:
                values = {
                    field.name: keys.cleaned(field.name, entries[field.name].get())
                    for field in item.fields
                }
            except keys.KeyProblem as exc:
                message.configure(text=str(exc), fg=k.ERR)
                return
            go.set_state(False)
            asking = [True]
            self._show_percent(
                Progress(3),
                lambda percent: message.configure(
                    text=f"Asking {item.title} (free)… {percent}%", fg=k.MUTED
                ),
                lambda: asking[0] and d.winfo_exists(),
            )

            def done(result, error):
                asking[0] = False
                if not d.winfo_exists():
                    return  # cancelled meanwhile: nothing is saved
                go.set_state(True)
                if error or result.state == "bad":
                    text = result.text if result else f"The test did not finish ({error})."
                    message.configure(text=f"{text} Nothing was saved.", fg=k.ERR)
                    return
                try:
                    keys.save(values)
                except keys.KeyProblem as exc:
                    message.configure(text=str(exc), fg=k.ERR)
                    return
                connections.remember(service_id, result)
                d.destroy()
                self.refresh()

            self._in_background(lambda: connections.test(service_id, values), done)

        go = k.Btn(
            buttons, "Test and save", submit, "primary", padx=16, height=36, parent_bg=k.SURF
        )
        go.pack(side="right")
        d.bind("<Return>", submit)
        d.bind("<Escape>", lambda _event: d.destroy())
        k.show_dialog(d)
        next(iter(entries.values())).focus_set()

    # ---------- health check ----------
    def shown(self):
        """The tab was opened: look for keys added in Windows and check once."""
        keys.refresh()
        self.refresh()
        self.spending.refresh()
        self.nasheeds.refresh()
        if self.checks is None:
            self.check()

    def check(self):
        if self.checking:
            return
        self.checking = True
        self.again.set_state(False)

        def done(result, error):
            self.checking = False
            self.checks = result or [
                health.Check("all", "Health check", "warn", f"It did not finish ({error}).")
            ]
            self.again.set_text("Check again")
            self.again.set_state(True)
            self._draw_health()
            self._draw_overall()

        progress = Progress(1)

        def show(percent):
            text = f"Checking… {percent}%"
            self.again.set_text(text)
            if self.checks is None:
                self.overall.set(text, self.kit.DIM)
                self.check_label.configure(text=text)

        self._show_percent(progress, show, lambda: self.checking)
        self._in_background(lambda: health.run(progress.report), done)

    def _draw_health(self):
        k, tk = self.kit, self.kit.tk
        for child in self.health_box.winfo_children():
            child.destroy()
        if self.checks is None:
            self.check_label = tk.Label(
                self.health_box, text="Not checked yet", bg=k.SURF, fg=k.MUTED, font=(k.SANS, 10)
            )
            self.check_label.pack(anchor="w", pady=k.px(8))
            return
        colors = {"ok": k.OK, "warn": k.WARN, "bad": k.ERR}
        for index, check in enumerate(self.checks):
            if check.id == "youtube" and self.downloader:
                check = self.downloader
            if index:
                tk.Frame(self.health_box, bg=k.LINE, height=1).pack(fill="x")
            row = tk.Frame(self.health_box, bg=k.SURF)
            row.pack(fill="x", pady=k.px(7))
            size = k.px(10)
            dot = tk.Label(row, bg=k.SURF, bd=0)
            dot.image = k.ui.shapes.dot(size, colors[check.state])
            dot.configure(image=dot.image)
            dot.pack(side="left", padx=(0, k.px(12)))
            tk.Label(
                row,
                text=check.title,
                bg=k.SURF,
                fg=k.FG,
                font=(k.SEMI, 10),
                width=19,
                anchor="w",
            ).pack(side="left")
            if check.fix:
                working = check.fix == "update" and self.updating
                button = k.Btn(
                    row,
                    "Checking… 0%" if working else check.fix_label,
                    lambda chosen=check.fix: self.fix(chosen),
                    "ghost" if check.state == "ok" else "secondary",
                    padx=12,
                    height=30,
                    parent_bg=k.SURF,
                    enabled=not working,
                )
                button.pack(side="right", padx=(k.px(8), 0))
                if working:
                    self._show_percent(
                        self.update_progress,
                        lambda percent, made=button: made.set_text(f"Checking… {percent}%"),
                        lambda made=button: self.updating and made.winfo_exists(),
                    )
            text = tk.Label(
                row,
                text=check.text,
                bg=k.SURF,
                fg=k.MUTED if check.state == "ok" else k.FG,
                font=(k.SANS, 9),
                justify="left",
                anchor="w",
            )
            text.pack(side="left", fill="x", expand=True)
            text.bind(
                "<Configure>",
                lambda event, label=text: label.configure(wraplength=max(120, event.width)),
            )
        self._bind_wheel(self.health_box)

    def fix(self, kind):
        if kind == "storage":
            webbrowser.open("ms-settings:storagesense")
        elif self.actions.busy():
            self.kit.alert("Wait for the current work to finish, then try again.", "info")
        elif kind == "update":
            self.updating = True
            self.update_progress = Progress(25)
            self._draw_health()

            def updated(result):
                self.updating = False
                self.downloader = result
                self.check()

            self.actions.update(updated)
        elif self.kit.messagebox.askyesno(
            APP_NAME,
            "Repair the app?\n\nThe app closes and its installer opens in a new window. It "
            "downloads only what is missing, updates the app's components and opens the app "
            "again. Your projects and keys are not touched.",
        ):
            self.actions.repair()
