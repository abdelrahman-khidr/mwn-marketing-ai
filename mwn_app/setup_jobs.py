"""Two sections of the Setup tab: "What runs what" and "Spending" (2.9.54).

They only show and save choices. ``jobs.py`` holds the table of jobs, levels,
backups and prices; ``spending.py`` adds up the month.
"""

from __future__ import annotations

from types import SimpleNamespace

from . import jobs, spending

CHOICE_WIDTH = 28  # average characters: the longest label must fit


class JobsSection:
    """One row per job: what it does, what does it, and what steps in."""

    def __init__(self, setup):
        self.setup, self.kit = setup, setup.kit
        self.rows: dict[str, SimpleNamespace] = {}
        self.details = False
        k, tk = self.kit, self.kit.tk
        head = setup._heading("What runs what", "Changes apply to the next request.")
        self.toggle = k.Btn(
            head, "Show details", self.switch, "ghost", padx=12, height=32, parent_bg=k.BG
        )
        self.toggle.pack(side="right")
        outer, box = k.card(setup.area, pad_y=10)
        outer.pack(fill="x", padx=(0, k.px(12)), pady=(0, k.px(12)))
        self.wrapped = [self._text(box, self._intro(), k.MUTED)]
        self.wrapped[0].pack(fill="x", pady=(k.px(2), k.px(8)))
        self.table = tk.Frame(box, bg=k.SURF)
        self.table.pack(fill="x")
        self.table.columnconfigure(0, weight=1)
        for column, title in ((1, "Runs on"), (2, "If that fails")):
            tk.Label(self.table, text=title, bg=k.SURF, fg=k.MUTED, font=(k.SEMI, 9)).grid(
                row=0, column=column, sticky="w", padx=(k.px(14), 0)
            )
        for number, item in enumerate(jobs.JOBS):
            self._row(number * 2 + 1, item)
        self.table.bind("<Configure>", self._wrap)
        self.refresh()

    @staticmethod
    def _intro():
        return (
            "Best quality, Balanced and Low cost are ChatGPT models, from strongest to "
            "cheapest. Prices are the usual cost at list price. A free backup steps in by "
            "itself; a paid one asks you first, because a failed request may already have been "
            "charged."
        )

    def _text(self, parent, text, color, font=None):
        k = self.kit
        return k.tk.Label(
            parent,
            text=text,
            bg=k.SURF,
            fg=color,
            font=font or (k.SANS, 9),
            justify="left",
            anchor="w",
        )

    def _wrap(self, event):
        choices = sum(self.table.grid_bbox(column, 1)[2] for column in (1, 2))
        width = max(self.kit.px(200), event.width - choices - self.kit.px(24))
        for row in self.rows.values():
            row.text.configure(wraplength=width)
            row.detail.configure(wraplength=width)
        self.wrapped[0].configure(wraplength=max(self.kit.px(240), event.width))

    def _choice(self, line, column, options, save):
        """A drop-down of (value, label) pairs, or plain text for a single one."""
        k = self.kit
        if len(options) < 2:
            text = options[0][1] if options else "Not needed"
            made = self._text(self.table, text, k.MUTED)
            made.grid(row=line, column=column, sticky="w", padx=(k.px(14), 0))
            return None
        made = k.ttk.Combobox(
            self.table,
            state="readonly",
            width=CHOICE_WIDTH,
            style="Dark.TCombobox",
            font=(k.SANS, 9),
        )
        made.grid(row=line, column=column, sticky="w", padx=(k.px(14), 0))

        def chosen(_event):
            save(options[made.current()][0])
            made.selection_clear()
            self.refresh()

        made.bind("<<ComboboxSelected>>", chosen)
        return made

    def _row(self, line, item):
        k, tk = self.kit, self.kit.tk
        tk.Frame(self.table, bg=k.LINE, height=1).grid(
            row=line, column=0, columnspan=3, sticky="ew", pady=k.px(7)
        )
        words = tk.Frame(self.table, bg=k.SURF)
        words.grid(row=line + 1, column=0, sticky="ew")
        self._text(words, item.title, k.FG, (k.SEMI, 10)).pack(fill="x")
        text = self._text(words, f"{item.text} {item.sends}", k.MUTED)
        text.pack(fill="x")
        row = SimpleNamespace(text=text, detail=self._text(words, "", k.MUTED))
        row.level = self._choice(
            line + 1,
            1,
            [(name, jobs.level_label(item.id, name)) for name in item.levels],
            lambda value: self._save(jobs.set_level, item.id, value),
        )
        row.backup = self._choice(
            line + 1,
            2,
            [(name, name) for name in item.backups],
            lambda value: self._save(jobs.set_backup, item.id, value),
        )
        self.rows[item.id] = row

    def _save(self, save, job_id, value):
        try:
            save(job_id, value)
        except OSError as exc:
            self.kit.alert(f"The choice could not be saved: {exc}")

    def _detail(self, item):
        level = jobs.level(item.id)
        if item.id == "transcribe":
            return "Whisper, on this PC's graphics card or processor."
        if level == "pc":
            return "The local AI model in Ollama. Slower, and weaker at judging whole stories."
        model, (sent, answered) = jobs.model(item.id), item.tokens
        price_in, _cached, price_out = jobs.price(model)
        return (
            f"Model {model}: ${price_in:.2f} per million tokens sent, ${price_out:.2f} per "
            f"million answered. Usual use {item.unit}: {sent:,} sent, {answered:,} answered."
        )

    def switch(self):
        self.details = not self.details
        self.toggle.set_text("Hide details" if self.details else "Show details")
        self.refresh()

    def refresh(self):
        for item in jobs.JOBS:
            row = self.rows[item.id]
            if row.level:
                row.level.configure(
                    values=[jobs.level_label(item.id, name) for name in item.levels]
                )
                row.level.current(item.levels.index(jobs.level(item.id)))
            if row.backup:
                on_pc = jobs.level(item.id) == "pc"
                row.backup.configure(
                    values=["Not needed"]
                    if on_pc
                    else [jobs.backup_label(item.id, name) for name in item.backups],
                    state="disabled" if on_pc else "readonly",
                )
                if on_pc:
                    row.backup.set("Not needed")
                else:
                    row.backup.current(item.backups.index(jobs.backup(item.id)))
            row.detail.configure(text=self._detail(item))
            if self.details:
                row.detail.pack(fill="x")
            else:
                row.detail.pack_forget()


class SpendingSection:
    """This month's estimate per job, and the amount to warn at."""

    def __init__(self, setup):
        self.setup, self.kit = setup, setup.kit
        k, tk = self.kit, self.kit.tk
        head = setup._heading("Spending", "This month, estimated at list prices.")
        self.total = tk.Label(head, bg=k.BG, fg=k.FG, font=(k.SEMI, 13))
        self.total.pack(side="right")
        outer, box = k.card(setup.area, pad_y=10)
        outer.pack(fill="x", padx=(0, k.px(12)), pady=(0, k.px(12)))
        self.list = tk.Frame(box, bg=k.SURF)
        self.list.pack(fill="x")
        self.list.columnconfigure(0, weight=1)
        line = tk.Frame(box, bg=k.SURF)
        line.pack(fill="x", pady=(k.px(12), 0))
        tk.Label(
            line, text="Warn me when a month reaches  $", bg=k.SURF, fg=k.FG, font=(k.SANS, 10)
        ).pack(side="left")
        frame = tk.Frame(line, bg=k.SURF2, highlightbackground=k.BORDER, highlightthickness=1)
        frame.pack(side="left")
        self.entry = tk.Entry(
            frame,
            bg=k.SURF2,
            fg=k.FG,
            insertbackground=k.FG,
            relief="flat",
            bd=0,
            highlightthickness=0,
            font=(k.SANS, 10),
            width=8,
        )
        self.entry.pack(padx=k.px(8), pady=k.px(5))
        self.entry.bind("<Return>", self.save)
        k.Btn(line, "Save", self.save, "secondary", padx=14, height=32, parent_bg=k.SURF).pack(
            side="left", padx=(k.px(8), 0)
        )
        self.message = tk.Label(line, bg=k.SURF, fg=k.MUTED, font=(k.SANS, 9), anchor="w")
        self.message.pack(side="left", padx=(k.px(12), 0))
        self.note = tk.Label(
            box,
            text="Only this app's own requests are counted, from the moment they are answered. "
            "Your account page at OpenAI shows the real bill.",
            bg=k.SURF,
            fg=k.MUTED,
            font=(k.SANS, 9),
            justify="left",
            anchor="w",
        )
        self.note.pack(fill="x", pady=(k.px(8), 0))
        box.bind(
            "<Configure>",
            lambda event: self.note.configure(wraplength=max(k.px(240), event.width - k.px(40))),
        )
        self._show_limit()
        self.refresh()

    def _show_limit(self):
        self.entry.delete(0, "end")
        most = spending.limit()
        if most:
            self.entry.insert(0, f"{most:.2f}".removesuffix(".00"))
        self.message.configure(
            text="The app then asks before the next paid request." if most else "No limit set.",
            fg=self.kit.MUTED,
        )

    def save(self, _event=None):
        try:
            spending.set_limit(self.entry.get())
        except (ValueError, OSError) as exc:
            self.message.configure(text=str(exc), fg=self.kit.ERR)
            return
        self._show_limit()
        self.message.configure(text="Saved. " + self.message.cget("text"), fg=self.kit.OK)
        self.refresh()

    def refresh(self):
        k, tk = self.kit, self.kit.tk
        month = spending.month()
        over = spending.over_limit()
        self.total.configure(text=f"${month.usd:.2f}", fg=k.WARN if over else k.FG)
        for child in self.list.winfo_children():
            child.destroy()

        def line(number, title, count, amount):
            for column, text in enumerate((title, count, amount)):
                tk.Label(
                    self.list,
                    text=text,
                    bg=k.SURF,
                    fg=k.MUTED if column == 1 else k.FG,
                    font=(k.SANS, 10),
                ).grid(
                    row=number,
                    column=column,
                    sticky="w" if column == 0 else "e",
                    padx=(0 if column == 0 else k.px(24), 0),
                    pady=k.px(3),
                )

        for number, row in enumerate(month.rows):
            count = f"{row.requests} request{'' if row.requests == 1 else 's'}"
            amount = f"${row.usd:.2f}" if row.usd >= 0.01 else "under $0.01"
            line(number, row.title, count, amount)
        if not month.rows:
            line(0, "Nothing yet this month.", "", "")
        if month.unpriced:
            line(len(month.rows), "Other models, price unknown", str(month.unpriced), "")
        self.setup._bind_wheel(self.list)
