"""The Nasheeds tab inside Setup: listen, set tones, add and delete (2.9.67)."""

from __future__ import annotations

import tempfile
import threading
from pathlib import Path
from tkinter import filedialog

from . import audio_mix, nasheeds
from .config import APP_NAME
from .progress import Progress
from .settings import default_nasheed_volume, save_settings

PREVIEW_SECONDS = 90


class Listen:
    """Plays the start of a sound file; one at a time."""

    def __init__(self):
        self.folder = tempfile.TemporaryDirectory(prefix="mwn-listen-", ignore_cleanup_errors=True)
        self.count = 0

    def prepare(self, path) -> Path:
        self.count += 1
        target = Path(self.folder.name) / f"{self.count}.wav"
        result = nasheeds.run_ffmpeg(
            ["-loglevel", "error", "-y", "-i", str(path), "-t", str(PREVIEW_SECONDS), "-vn",
             "-ac", "2", "-ar", "44100", "-c:a", "pcm_s16le", str(target)]
        )  # fmt: skip
        if result.returncode:
            raise RuntimeError("This file could not be played.")
        return target

    @staticmethod
    def play(wav: Path) -> None:
        import winsound

        winsound.PlaySound(str(wav), winsound.SND_FILENAME | winsound.SND_ASYNC)

    @staticmethod
    def stop() -> None:
        import winsound

        winsound.PlaySound(None, 0)


class NasheedsSection:
    """The nasheed library, filling ``page``."""

    def __init__(self, setup, page):
        self.page = page
        self.setup, self.kit = setup, setup.kit
        self.window, self.call = setup.window, setup.actions.call
        self.items: list[dict] = []
        self.playing = ""
        self.token = 0
        self.busy = False
        self.listen = Listen()
        self._build()

    def _build(self):
        k, tk = self.kit, self.kit.tk
        self._new_clips()
        head = tk.Frame(self.page, bg=k.BG)
        head.pack(fill="x", pady=(k.px(10), k.px(8)))
        tk.Label(head, text="My library", bg=k.BG, fg=k.FG, font=(k.SEMI, 13)).pack(side="left")
        tk.Label(
            head, text="New clips pick from it by tone.", bg=k.BG, fg=k.MUTED, font=(k.SANS, 9)
        ).pack(side="left", padx=(k.px(12), 0), pady=(k.px(4), 0))
        self.add_button = k.Btn(
            head, "Add files…", self.add_files, "primary", padx=14, height=32, parent_bg=k.BG
        )
        self.add_button.pack(side="right")
        self.count = tk.Label(head, bg=k.BG, fg=k.MUTED, font=(k.SANS, 9))
        self.count.pack(side="right", padx=(0, k.px(12)))
        self.box = k.ttk.Frame(
            self.page, style="Card.TFrame"
        )
        canvas = self.canvas = tk.Canvas(
            self.box, bg=k.SURF, highlightthickness=0, width=10, height=10
        )
        bar = k.ttk.Scrollbar(
            self.box, orient="vertical", command=canvas.yview, style="Card.Vertical.TScrollbar"
        )
        canvas.configure(yscrollcommand=bar.set, yscrollincrement=k.px(16))
        bar.pack(side="right", fill="y", padx=k.px(3), pady=k.px(8))
        canvas.pack(side="left", fill="both", expand=True, padx=(k.px(6), 0), pady=k.px(6))
        area = self.area = tk.Frame(canvas, bg=k.SURF)
        inside = canvas.create_window((0, 0), window=area, anchor="nw")

        def fit(_event=None):
            canvas.itemconfigure(inside, width=canvas.winfo_width())
            height = max(area.winfo_reqheight(), canvas.winfo_height())
            canvas.configure(scrollregion=(0, 0, canvas.winfo_width(), height))

        canvas.bind("<Configure>", fit)
        area.bind("<Configure>", fit)
        self.note = tk.Label(
            self.page, bg=k.BG, fg=k.MUTED, font=(k.SANS, 9), anchor="w", justify="left"
        )
        # The note first, so a low window shortens the list and not the note.
        self.note.pack(side="bottom", fill="x", pady=(k.px(8), 0))
        self.box.pack(fill="both", expand=True)
        self.note.bind(
            "<Configure>", lambda event: self.note.configure(wraplength=max(200, event.width))
        )
        self._say()

    def _new_clips(self):
        """What new clips get. The switch is the same one as on the Create page."""
        k, tk = self.kit, self.kit.tk
        outer, row = k.card(self.page, pad_y=10)
        outer.pack(fill="x", pady=(k.px(6), 0))
        actions = self.setup.actions
        k.ui.check(
            row, "Add a nasheed to new clips", actions.auto_nasheed, actions.save_auto_nasheed
        ).pack(side="left")
        self.volume_text = tk.Label(
            row, bg=k.SURF, font=(k.SANS, 9), width=26, anchor="w", justify="left"
        )
        self.volume_text.pack(side="right")
        self.volume = k.ui.Slider(row, 5, 100, 5, length=190)
        self.volume.pack(side="right", padx=(k.px(10), k.px(12)))
        tk.Label(row, text="Default volume", bg=k.SURF, fg=k.FG, font=(k.SANS, 10)).pack(
            side="right"
        )
        self.show_saved_volume()
        # The app can be open twice: the other window may have changed it.
        outer.bind("<Enter>", self.show_saved_volume)

    def show_saved_volume(self, _event=None):
        """The slider always shows the volume that new clips really get."""
        self.volume.command = None
        self.volume.set(default_nasheed_volume())
        self.volume.command = self._volume_moved
        self._show_volume()

    def _show_volume(self):
        value = int(self.volume.get())
        gap = audio_mix.below_speaker_db({"nasheed": "x", "volume": value, "speaker": 100})
        close = gap < 10  # the editor warns from the same level
        text = "may cover the speaker" if close else ""
        if value == audio_mix.RECOMMENDED:
            text = "recommended"
        self.volume_text.configure(
            text=f"{value}%  ·  {text}" if text else f"{value}%",
            fg=self.kit.WARN if close else self.kit.MUTED,
        )

    def _volume_moved(self, _value):
        self._show_volume()
        save_settings(nasheed_volume=int(self.volume.get()))

    def _wheel(self, event):
        if self.canvas.yview() != (0.0, 1.0):
            self.canvas.yview_scroll(int(-event.delta / 120) * 3, "units")
        return "break"

    def _say(self, text="", warn=False):
        default = (
            "The app can't check that a nasheed is halal, so listen to each one before you use it. "
            "The tones are the app's guess: change one if it sounds different to you."
        )
        self.note.configure(text=text or default, fg=self.kit.WARN if warn else self.kit.MUTED)

    # ---------- the list ----------
    def refresh(self):
        """Read the volume and the library again, without holding up the window."""
        self.show_saved_volume()
        self.token += 1
        token = self.token

        def work():
            items = nasheeds.library()
            self.call(lambda: self._show(token, items))

        threading.Thread(target=work, daemon=True).start()

    def _show(self, token, items):
        if token != self.token:
            return
        self.items = items
        self.draw()

    def draw(self):
        k = self.kit
        self.count.configure(text=f"{len(self.items)} nasheed{'s' if len(self.items) != 1 else ''}")
        for child in self.area.winfo_children():
            child.destroy()
        for item in self.items:
            length = int(item["seconds"])
            playing = self.playing == item["id"]
            play = self.stop if playing else (lambda i=item: self.play(i))
            self._row(
                item,
                f"{length // 60}:{length % 60:02}",
                [
                    ("✕", lambda i=item: self.remove(i), "ghost"),
                    ("Stop" if playing else "Play", play, "secondary"),
                ],
            )
        if not self.items:
            k.tk.Label(
                self.area, text="Empty. Add your sound files, or a ZIP of them, with Add files.",
                bg=k.SURF, fg=k.MUTED, font=(k.SANS, 10), justify="left", anchor="w",
            ).pack(fill="x", padx=k.px(16), pady=k.px(18))  # fmt: skip
        self._bind_wheel(self.box)

    def _bind_wheel(self, widget):
        widget.bind("<MouseWheel>", self._wheel)
        for child in widget.winfo_children():
            self._bind_wheel(child)

    def _row(self, item, detail, buttons):
        k, tk = self.kit, self.kit.tk
        row = tk.Frame(self.area, bg=k.SURF)
        row.pack(fill="x", padx=k.px(16), pady=(k.px(10), 0))
        # Packed before the text, so a long title is cut and not the buttons.
        for text, command, style in buttons:
            k.Btn(row, text, command, style, padx=12, height=32, parent_bg=k.SURF).pack(
                side="right", padx=(k.px(6), 0)
            )
        tone = k.ttk.Combobox(
            row, values=list(nasheeds.TONES.values()), state="readonly", width=11,
            font=(k.SANS, 10), style="Dark.TCombobox",
        )  # fmt: skip
        tone.set(nasheeds.TONES[item["tone"]])
        tone.bind("<<ComboboxSelected>>", lambda _event: self.set_tone(item, tone))
        tone.pack(side="right", padx=(k.px(6), k.px(6)))
        words = tk.Frame(row, bg=k.SURF)
        words.pack(side="left", fill="x", expand=True)
        for text, color, font in ((item["title"], k.FG, (k.SEMI, 10)), (detail, k.MUTED, (k.SANS, 9))):
            tk.Label(words, text=text, bg=k.SURF, fg=color, font=font, anchor="w").pack(fill="x")
        tk.Frame(self.area, bg=k.LINE, height=1).pack(fill="x", padx=k.px(16), pady=(k.px(10), 0))

    # ---------- actions ----------
    def play(self, item):
        self.stop(draw=False)
        key = self.playing = item["id"]
        self.draw()

        def work():
            try:
                wav = self.listen.prepare(item["path"])
            except Exception as exc:
                self.call(lambda exc=exc: (self.stop(), self._say(str(exc), True)))
                return
            self.call(lambda: self._start(key, wav))

        threading.Thread(target=work, daemon=True).start()

    def _start(self, key, wav):
        if self.playing != key:
            return  # stopped, or another one was chosen meanwhile
        self.listen.play(wav)
        seconds = max(1.0, (wav.stat().st_size - 44) / (44100 * 4))
        self.window.after(
            int(seconds * 1000) + 300, lambda: self.stop() if self.playing == key else None
        )

    def stop(self, draw=True):
        if not self.playing:
            return
        self.playing = ""
        self.listen.stop()
        if draw:
            self.draw()

    def set_tone(self, item, box):
        box.selection_clear()
        tone = next(key for key, name in nasheeds.TONES.items() if name == box.get())
        if tone == item["tone"]:
            return
        try:
            nasheeds.set_tone(item["id"], tone)
        except OSError as exc:
            box.set(nasheeds.TONES[item["tone"]])
            self._say(f"The tone could not be saved: {exc}", True)
            return
        item.update(tone=tone, tone_by="you")
        self._say(f"“{item['title']}” is now {nasheeds.TONES[tone]}.")

    def remove(self, item):
        if not self.kit.messagebox.askyesno(
            APP_NAME,
            f"Delete “{item['title']}” from your library?\n\nClips that already have it keep their sound.",
        ):
            return
        self.stop(draw=False)
        try:
            nasheeds.remove(item["id"])
        except OSError as exc:
            self._say(f"It could not be deleted: {exc}", True)
        self.refresh()

    def add_files(self):
        if self.busy:
            return
        kinds = " ".join(f"*{ending}" for ending in (*nasheeds.SOUND_FILES, ".zip"))
        paths = filedialog.askopenfilenames(
            parent=self.window,
            title="Add nasheeds",
            initialdir=str(Path.home() / "Downloads"),
            filetypes=[("Nasheeds", kinds)],
        )
        if not paths:
            return
        self.busy = True
        self.add_button.set_state(False)
        progress = Progress(4)  # seconds for one nasheed

        def show_percent():
            if self.busy and self.note.winfo_exists():
                self._say(f"Adding the nasheeds and listening to their tone… {progress.value()}%")
                self.note.after(250, show_percent)

        show_percent()

        def work():
            try:
                result = nasheeds.add(paths, progress.report)
                failed = result["failed"]
                text = f"Added {len(result['added'])} to your library."
                if failed:
                    text += " Not added: " + "; ".join(failed[:3])
            except Exception as exc:
                failed, text = [str(exc)], f"The nasheeds could not be added: {exc}"
            self.call(lambda: self._added(text, bool(failed)))

        threading.Thread(target=work, daemon=True).start()

    def _added(self, text, warn):
        self.busy = False
        self.add_button.set_state(True)
        self._say(text, warn)
        self.refresh()
